package nextupdate

import (
	"bytes"
	"context"
	"errors"
)

// UpdateFloor is the committed high-water, not a lower version deliberately
// restored with explicit recovery. The active signed slot is reverified under
// the same shared launch lease while reading its ledger.
func (i *Installer) UpdateFloor() (string,error) {
	if i==nil { return "",errors.New("installed coordinator not initialized") }
	l,err:=i.OpenActive()
	if err!=nil { return "",err }
	defer l.Close()
	s,err:=i.state()
	if err!=nil { return "",err }
	return s.Floor,nil
}

// ApplyExplicit is a separate user-directed operation for exactly the
// requested version. Discovery and all normal launches remain noninstalling;
// the RequiredNotice bit is not authorization for this operation.
func (f *OfficialFeed) ApplyExplicit(ctx context.Context, i *Installer, requested string, probe Probe) error {
	return f.applyExplicit(ctx,i,requested,probe,"")
}

// An isolated staging root may be injected only by package tests.
func (f *OfficialFeed) applyExplicit(ctx context.Context, i *Installer, requested string, probe Probe, testRoot string) (problem error) {
	if ctx==nil || probe==nil || i==nil || f==nil || !bytes.Equal(f.pinned,i.key) {
		return errors.New("activation and official feed must use the same installed publisher key")
	}
	if _,valid:=version(requested); !valid {
		return errors.New("an explicit canonical official update version is required")
	}
	floor,err:=i.UpdateFloor()
	if err!=nil { return err }
	o,ok,err:=f.Discover(ctx,floor)
	if err!=nil { return err }
	if !ok || o.Version()!=requested {
		return ErrOfficialOfferChanged
	}
	return f.applySelected(ctx,i,o,probe,testRoot,nil)
}

// All policy and explicit paths share the exact offered receipt. In
// particular a signed Required notice cannot mutate into an optional package
// during a formerly permitted automatic install.
func (f *OfficialFeed) applySelected(ctx context.Context, i *Installer, o OfficialOffer, probe Probe, testRoot string, guard func() (func(),error)) (problem error) {
	if i==nil || f==nil || !bytes.Equal(f.pinned,i.key) || (f.controlStore!=nil && f.controlStore!=i) || o.feed!=f || !o.a.verified || probe==nil {
		return errors.New("official offer did not match the installed WebView2 lane")
	}
	requested,floor:=o.Version(),o.floor
	archive,err:=f.Download(ctx,o)
	if err!=nil { return err }
	if err:=ctx.Err();err!=nil { return err }
	var s Staged
	if testRoot=="" {
		s,err=o.a.Stage(bytes.NewReader(archive))
	} else {
		s,err=o.a.stageIn(testRoot,bytes.NewReader(archive))
	}
	if err!=nil { return err }
	defer func(){
		discardErr:=s.Discard()
		if problem!=nil { problem=errors.Join(problem,discardErr) }
		// A cache cleanup error is not evidence that a committed install failed.
	}()
	lookup:=func(ctx context.Context, tag string)([]byte,[]byte,error){
		if tag!=requested { return nil,nil,ErrOfficialOfferChanged }
		a,raw,sig,err:=f.exactSigned(ctx,tag,floor)
		if err!=nil { return nil,nil,err }
		if a.info!=o.a.info { return nil,nil,ErrOfficialOfferChanged }
		if err:=f.revalidateControl(ctx,o);err!=nil { return nil,nil,err }
		return raw,sig,nil
	}
	// This takes the exclusive last-close lease, rechecks the durable floor,
	// verifies the offer twice, requires native readiness and commits atomically.
	return i.apply(ctx,false,s,bytes.NewReader(archive),lookup,probe,func()(func(),error){
		unlock,err:=f.controlCommitGuard(o)
		if err!=nil { return nil,err }
		if guard==nil { return unlock,nil }
		localUnlock,err:=guard()
		if err!=nil { unlock();return nil,err }
		return func(){localUnlock();unlock()},nil
	})
}
