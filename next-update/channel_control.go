package nextupdate

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"time"
)

const (
	controlTag = "next-channel-control-v1"
	controlFile = "next-webview2-channel-policy.json"
	controlSignature = "next-webview2-channel-policy.sig"
	controlDomain = "Hwigoat The Next WebView2 channel policy v1\x00"
	controlMax = 2048
	controlRecord = "next-channel-control-state-v1"
	controlLock = ".next-channel-control-lock"
)

var ErrOfficialControl = errors.New("signed channel policy missing, invalid, expired, changed or replayed")

type channelControl struct {
	Schema uint32 `json:"schema"`
	Channel string `json:"channel"`
	Sequence uint64 `json:"sequence"`
	IssuedAt int64 `json:"issued_at"`
	ExpiresAt int64 `json:"expires_at"`
	Action string `json:"action"`
	Target string `json:"target"`
	MinimumFloor string `json:"minimum_floor"`
}

type acceptedControl struct {
	p channelControl
	Receipt controlReceipt
}

type controlReceipt struct {
	Sequence uint64 `json:"sequence"`
	SHA256 string `json:"sha256"`
}

func controlFresh(p channelControl, now time.Time) bool {
	n := now.Unix()
	return p.IssuedAt > 0 && p.IssuedAt <= n && p.ExpiresAt > n &&
		p.ExpiresAt-p.IssuedAt <= int64(14*24*time.Hour/time.Second)
}

func verifyControl(raw, encoded []byte, pinned ed25519.PublicKey, now time.Time) (acceptedControl,error) {
	var p channelControl
	if len(raw)==0 || len(raw)>controlMax || len(encoded)!=signatureBytes || len(pinned)!=ed25519.PublicKeySize {
		return acceptedControl{},ErrOfficialControl
	}
	sig,err:=base64.StdEncoding.Strict().DecodeString(string(encoded))
	if err!=nil || base64.StdEncoding.EncodeToString(sig)!=string(encoded) || !ed25519.Verify(pinned,append([]byte(controlDomain),raw...),sig) {
		return acceptedControl{},ErrOfficialControl
	}
	if err:=json.Unmarshal(raw,&p);err!=nil { return acceptedControl{},ErrOfficialControl }
	canonical,err:=json.Marshal(p)
	if err!=nil || !bytes.Equal(canonical,raw) || p.Schema!=1 || p.Channel!=channel || p.Sequence==0 || !controlFresh(p,now) {
		return acceptedControl{},ErrOfficialControl
	}
	switch p.Action {
	case "pause":
		if p.Target!="" || p.MinimumFloor!="" { return acceptedControl{},ErrOfficialControl }
	case "offer":
		t,okT:=version(p.Target)
		m,okM:=version(p.MinimumFloor)
		if !okT || !okM || newer(releaseOrder{1,3,1,0},m) || !newer(t,m) {
			return acceptedControl{},ErrOfficialControl
		}
	default:
		return acceptedControl{},ErrOfficialControl
	}
	sum:=sha256.Sum256(raw)
	return acceptedControl{p:p,Receipt:controlReceipt{Sequence:p.Sequence,SHA256:hex.EncodeToString(sum[:])}},nil
}

func (i *Installer) acceptedControlReceipt() (controlReceipt,error) {
	b,err:=readRegular(filepath.Join(i.root,controlRecord),256)
	if err!=nil { return controlReceipt{},err }
	var r controlReceipt
	if err:=json.Unmarshal(b,&r);err!=nil { return controlReceipt{},ErrOfficialControl }
	can,err:=json.Marshal(r)
	digest,hexErr:=hex.DecodeString(r.SHA256)
	if err!=nil || !bytes.Equal(can,b) || r.Sequence==0 || hexErr!=nil || len(digest)!=sha256.Size ||
		hex.EncodeToString(digest)!=r.SHA256 {
		return controlReceipt{},ErrOfficialControl
	}
	return r,nil
}

func (i *Installer) rememberControl(p acceptedControl) error {
	if err:=checkRoot(i.root);err!=nil { return err }
	lock,err:=takeLock(filepath.Join(i.root,controlLock),true)
	if err!=nil { return err }
	defer lock.Close()
	previous,err:=i.acceptedControlReceipt()
	if err!=nil && !errors.Is(err,os.ErrNotExist) { return err }
	if p.Receipt.Sequence<previous.Sequence || (p.Receipt.Sequence==previous.Sequence && p.Receipt!=previous) {
		return ErrOfficialControl
	}
	if p.Receipt==previous { return nil }
	body,err:=json.Marshal(p.Receipt)
	if err!=nil { return err }
	tmp,err:=os.CreateTemp(i.root,".next-control-")
	if err!=nil { return err }
	defer os.Remove(tmp.Name())
	if err:=writeSync(tmp,body);err!=nil { return err }
	return atomicReplace(tmp.Name(),filepath.Join(i.root,controlRecord))
}

func (f *OfficialFeed) currentControl(ctx context.Context) (acceptedControl,error) {
	ctx,cancel:=context.WithTimeout(ctx,30*time.Second)
	defer cancel()
	raw,ok,err:=f.get(ctx,assetRoot+controlTag+"/"+controlFile,controlMax,false)
	if err!=nil || !ok { return acceptedControl{},errors.Join(ErrOfficialControl,err) }
	sig,ok,err:=f.get(ctx,assetRoot+controlTag+"/"+controlSignature,signatureBytes,true)
	if err!=nil || !ok { return acceptedControl{},errors.Join(ErrOfficialControl,err) }
	control,err:=verifyControl(raw,sig,f.pinned,time.Now())
	if err!=nil { return acceptedControl{},err }
	if err:=f.controlStore.rememberControl(control);err!=nil { return acceptedControl{},err }
	return control,nil
}

func (f *OfficialFeed) revalidateControl(ctx context.Context,o OfficialOffer) error {
	if f.controlStore==nil { return nil } // Package-private historical fixture only.
	c,err:=f.currentControl(ctx)
	if err!=nil { return err }
	if c!=o.control { return ErrOfficialControl }
	return nil
}

func (f *OfficialFeed) controlCommitGuard(o OfficialOffer) (func(),error) {
	if f.controlStore==nil { return func(){},nil }
	i:=f.controlStore
	lock,err:=takeLock(filepath.Join(i.root,controlLock),false)
	if err!=nil { return nil,err }
	r,err:=i.acceptedControlReceipt()
	if err!=nil || r!=o.control.Receipt || !controlFresh(o.control.p,time.Now()) {
		_ = lock.Close()
		return nil,errors.Join(ErrOfficialControl,err)
	}
	return func(){ _=lock.Close() },nil
}
