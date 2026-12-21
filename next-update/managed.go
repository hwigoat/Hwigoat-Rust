package nextupdate

import (
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
)

// AutomaticPolicy is a per-user choice for this managed Next installation.
// Absent, malformed, or unavailable settings must never enable networking.
type AutomaticPolicy string

const (
	AutomaticOff AutomaticPolicy = "off"
	AutomaticRequiredAfterClose AutomaticPolicy = "required-after-close"
	policyRecord = "next-automatic-policy-v1"
	policyLock = ".next-automatic-policy-lock"
	managedAttemptLock = ".next-managed-update-attempt"
)

func (i *Installer) AutomaticPolicy() (AutomaticPolicy,error) {
	if i==nil { return AutomaticOff,errors.New("missing install coordinator") }
	if err:=checkRoot(i.root);err!=nil { return AutomaticOff,err }
	data,err:=readRegular(filepath.Join(i.root,policyRecord),64)
	if errors.Is(err,os.ErrNotExist){ return AutomaticOff,nil }
	if err!=nil { return AutomaticOff,err }
	switch string(data) {
	case "off\n": return AutomaticOff,nil
	case "required-after-close\n": return AutomaticRequiredAfterClose,nil
	default: return AutomaticOff,errors.New("automatic update policy is invalid; left disabled")
	}
}

// Only an explicit local choice should call this. Regular launches never
// create a setting record, and existing browsing preferences are untouched.
func (i *Installer) SetAutomaticPolicy(policy AutomaticPolicy) error {
	if i==nil || (policy!=AutomaticRequiredAfterClose && policy!=AutomaticOff) {
		return errors.New("unknown automatic update policy")
	}
	if err:=checkRoot(i.root);err!=nil { return err }
	lock,err:=takeLock(filepath.Join(i.root,policyLock),true)
	if err!=nil { return err }
	defer lock.Close()
	temp,err:=os.CreateTemp(i.root,".next-auto-choice-")
	if err!=nil { return err }
	defer os.Remove(temp.Name())
	if err:=writeSync(temp,[]byte(string(policy)+"\n"));err!=nil { return err }
	return atomicReplace(temp.Name(),filepath.Join(i.root,policyRecord))
}

func (i *Installer) automaticCommitGuard() (func(),error) {
	// A concurrent explicit disable either takes effect first and aborts
	// this commit, or takes effect immediately after the bounded pointer
	// transaction. No network or child process runs under the policy lock.
	lock,err:=takeLock(filepath.Join(i.root,policyLock),false)
	if err!=nil { return nil,err }
	policy,err:=i.AutomaticPolicy()
	if err!=nil || policy!=AutomaticRequiredAfterClose {
		_ = lock.Close()
		if err!=nil { return nil,err }
		return nil,errors.New("automatic update was disabled before committing")
	}
	return func(){ _=lock.Close() },nil
}

type ManagedOutcome struct {
	OfferVersion string
	Applied bool
	UpdateError error
}

// ManagedStart starts only the verified ordinary browser and returns its
// blocking wait callback. The ready probe is different: its profile is
// isolated and may not relaunch the user's browser.
type ManagedStart func(exe string)(wait func() error,err error)

func (i *Installer) RunManaged(ctx context.Context, start ManagedStart, probe Probe)(ManagedOutcome,error){
	return i.runManaged(ctx,start,probe,func()(*OfficialFeed,error){return i.OfficialFeed()},"",nil)
}

// The factory, temporary path, and completion barrier are package-private
// fixture seams. Installed programs never get these from a flag or setting.
func(i *Installer) runManaged(ctx context.Context,start ManagedStart,probe Probe,
	makeFeed func()(*OfficialFeed,error),testStageRoot string,checked func())(ManagedOutcome,error){
	var out ManagedOutcome
	if i==nil || ctx==nil || start==nil || probe==nil || makeFeed==nil {
		return out,errors.New("managed launcher not initialized")
	}
	l,err:=i.OpenActive()
	if err!=nil { return out,err }
	defer l.Close()
	wait,err:=start(l.Path())
	if err!=nil || wait==nil {
		if err==nil { err=errors.New("browser wait callback was unavailable") }
		return out,err
	}
	policy,err:=i.AutomaticPolicy()
	if err!=nil { out.UpdateError=err }
	if policy!=AutomaticRequiredAfterClose {
		return out,wait()
	}

	// One startup check while the windows are open, no background
	// download and no periodic check. Closing never waits on a slow feed.
	checkCtx,cancel:=context.WithCancel(ctx)
	defer cancel()
	type result struct{ f *OfficialFeed; offer OfficialOffer; found bool; err error }
	finished:=make(chan result,1)
	go func(){
		found:=result{}
		f,err:=makeFeed()
		if err==nil && (f==nil || !bytes.Equal(f.pinned,i.key)) {
			err=errors.New("startup feed does not match installed WebView2 publisher key")
		}
		if err==nil {
			state,e:=i.state() // the launch lease prevents pointer changes
			if e!=nil { err=e } else {
				found.f=f
				found.offer,found.found,err=f.Discover(checkCtx,state.Floor)
			}
		}
		found.err=err
		finished<-found
		if checked!=nil { checked() }
	}()
	if err:=wait();err!=nil {
		cancel()
		return out,err
	}
	var ready result
	select{
	case ready=<-finished:
	default:
		cancel()
		return out,nil
	}
	// Check result is fixed; close our last managed lease before applying.
	cancel()
	if err:=l.Close();err!=nil { out.UpdateError=err; return out,nil }
	if ready.err!=nil { out.UpdateError=ready.err; return out,nil }
	if !ready.found { return out,nil }
	out.OfferVersion=ready.offer.Version()
	if !ready.offer.RequiredNotice() { return out,nil }
	policy,err=i.AutomaticPolicy()
	if err!=nil || policy!=AutomaticRequiredAfterClose {
		out.UpdateError=err
		return out,nil
	}
	// A secondary launch may have returned after requesting an additional
	// window from the existing browser. Its companion/native lease protects
	// the install; skip without a download in that case.
	// Arbitrate the whole automatic download/stage/apply attempt separately
	// from the browser lease. Normal launches need not wait for a download,
	// but closely spaced closes must not fetch or stage the same ZIP twice.
	// The OS releases the attempt handle when a departing launcher dies.
	attempt,err:=takeLock(filepath.Join(i.root,managedAttemptLock),true)
	if err!=nil { return out,nil }
	defer attempt.Close()
	lck,err:=takeLock(filepath.Join(i.root,activationLock),true)
	if err!=nil { return out,nil }
	current,stateErr:=i.state()
	if err:=lck.Close();err!=nil { out.UpdateError=err;return out,nil }
	if stateErr!=nil { out.UpdateError=stateErr;return out,nil }
	// A prior updater may have committed after this launch discovered its
	// offer; never fetch on a stale floor. A later startup checks afresh.
	if current.Floor!=ready.offer.floor { return out,nil }
	err=ready.f.applySelected(ctx,i,ready.offer,probe,testStageRoot,i.automaticCommitGuard)
	if err!=nil { out.UpdateError=err;return out,nil }
	out.Applied=true
	return out,nil
}
