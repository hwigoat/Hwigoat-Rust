package nextupdate

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/tls"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"time"
)

const (
	apiHost = "api.github.com"
	githubHost = "github.com"
	assetHost = "release-assets.githubusercontent.com"
	apiRoot = "https://api.github.com/repos/hwigoat/Hwigoat-Rust/releases"
	assetRoot = "https://github.com/hwigoat/Hwigoat-Rust/releases/download/"
	releaseListLimit = 2 << 20
	signatureBytes = 88
)

var officialPublisherKey string // Build-time only; deliberately empty by default.

var (
	ErrOfficialOfferChanged = errors.New("official update disappeared or changed")
	ErrOfficialFeedUnavailable = errors.New("official update feed unavailable")
)

// OfficialFeed can only query the fixed public project release API and
// WebView2 asset names. It does not stage, install, prompt, or run an executable.
type OfficialFeed struct {
	client *http.Client
	pinned ed25519.PublicKey
}

// NewOfficialFeed never accepts a key, URL, proxy, or transport from a user,
// renderer, settings, package, or command argument. The installer must build
// with its audited publisher key. Missing keys do not enable discovery.
func NewOfficialFeed() (*OfficialFeed, error) {
	k, err := base64.StdEncoding.Strict().DecodeString(officialPublisherKey)
	if err != nil || len(k) != ed25519.PublicKeySize || base64.StdEncoding.EncodeToString(k) != officialPublisherKey {
		return nil, errors.New("official feed lacks the built-in WebView2 trust anchor")
	}
	transport := &http.Transport{
		DialContext: (&net.Dialer{Timeout: 10*time.Second, KeepAlive: 30*time.Second}).DialContext,
		ForceAttemptHTTP2: true,
		TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12},
		TLSHandshakeTimeout: 10*time.Second,
		ResponseHeaderTimeout: 15*time.Second,
		IdleConnTimeout: 60*time.Second,
		MaxIdleConnsPerHost: 2,
		MaxResponseHeaderBytes: 64<<10,
		DisableCompression: true,
		// No environment-proxy or cookie/credential substitution for this lane.
	}
	return newOfficialFeed(transport, k), nil
}

// The only transport-injection seam is package-private for offline fixtures.
func newOfficialFeed(transport http.RoundTripper, pinned ed25519.PublicKey) *OfficialFeed {
	return &OfficialFeed{
		client: &http.Client{Transport: transport, Timeout: 3*time.Minute, CheckRedirect: officialRedirect},
		pinned: bytes.Clone(pinned),
	}
}

func fixedRequest(u *url.URL) bool {
	if u.Scheme!="https" || u.User!=nil || u.Fragment!="" || u.RawPath!="" {
		return false
	}
	switch u.Host {
	case apiHost:
		const p="/repos/hwigoat/Hwigoat-Rust/releases"
		if u.Path==p {
			return u.RawQuery=="per_page=30"
		}
		if tag,found:=strings.CutPrefix(u.Path,p+"/tags/");found && u.RawQuery=="" {
			_,valid:=version(tag)
			return valid
		}
	case githubHost:
		if u.RawQuery!="" { return false }
		const p="/hwigoat/Hwigoat-Rust/releases/download/"
		tail,found:=strings.CutPrefix(u.Path,p)
		tag,name,split:=strings.Cut(tail,"/")
		_,valid:=version(tag)
		return found && split && valid && (name==manifestFile || name==signatureFile || name==archiveName(tag))
	}
	return false
}

func officialRedirect(next *http.Request, via []*http.Request) error {
	u := next.URL
	if len(via) != 1 || via[0].URL.Host != githubHost || !fixedRequest(via[0].URL) || next.Method != http.MethodGet ||
		u.Scheme != "https" || u.Host != assetHost || u.User != nil || u.Fragment != "" ||
		u.Path == "" || u.Path == "/" {
		return errors.New("unapproved official-feed redirect")
	}
	next.Header.Del("Authorization")
	next.Header.Del("Proxy-Authorization")
	next.Header.Del("Cookie")
	next.Header.Del("Referer")
	return nil
}

func (f *OfficialFeed) get(ctx context.Context, raw string, limit int64, exact bool) ([]byte, bool, error) {
	if f == nil || f.client == nil || len(f.pinned) != ed25519.PublicKeySize || ctx == nil {
		return nil,false,errors.New("official feed not initialized")
	}
	req, err := http.NewRequestWithContext(ctx,http.MethodGet,raw,nil)
	if err != nil { return nil,false,ErrOfficialFeedUnavailable }
	if !fixedRequest(req.URL) {
		return nil,false,ErrOfficialFeedUnavailable
	}
	req.Header.Set("User-Agent","Hwigoat-The-Next-WebView2-Update")
	req.Header.Set("Cache-Control","no-cache")
	req.Header.Set("Accept-Encoding","identity")
	if req.URL.Host==apiHost {
		req.Header.Set("Accept","application/vnd.github+json")
		req.Header.Set("X-GitHub-Api-Version","2022-11-28")
	}
	res,err:=f.client.Do(req)
	if err!=nil { return nil,false,fmt.Errorf("%w: request blocked or incomplete",ErrOfficialFeedUnavailable) }
	defer res.Body.Close()
	if res.StatusCode==http.StatusNotFound || res.StatusCode==http.StatusGone { return nil,false,nil }
	encoding:=res.Header.Get("Content-Encoding")
	if res.StatusCode!=http.StatusOK || (encoding!="" && encoding!="identity") || res.Uncompressed ||
		res.ContentLength>limit || (exact && res.ContentLength>=0 && res.ContentLength!=limit) {
		return nil,false,fmt.Errorf("%w: invalid response (%d)",ErrOfficialFeedUnavailable,res.StatusCode)
	}
	body,err:=io.ReadAll(io.LimitReader(res.Body,limit+1))
	if err!=nil || int64(len(body))>limit || (res.ContentLength>=0 && int64(len(body))!=res.ContentLength) ||
		(exact && int64(len(body))!=limit) {
		return nil,false,fmt.Errorf("%w: response length mismatch",ErrOfficialFeedUnavailable)
	}
	return body,true,nil
}

func (f *OfficialFeed) asset(ctx context.Context, t, name string, size int64, exact bool) ([]byte, bool, error) {
	if _,ok:=version(t); !ok { return nil,false,ErrOfficialOfferChanged }
	switch name {
	case manifestFile:
		if size!=manifestMax || exact { return nil,false,ErrOfficialOfferChanged }
	case signatureFile:
		if size!=signatureBytes || !exact { return nil,false,ErrOfficialOfferChanged }
	case archiveName(t):
		if size<=0 || size>artifactMax || !exact { return nil,false,ErrOfficialOfferChanged }
	default:
		return nil,false,ErrOfficialOfferChanged
	}
	return f.get(ctx,assetRoot+t+"/"+name,size,exact)
}

// OfficialOffer is publisher-authenticated presentation data, not approval
// to install. The Required bit is never interpreted as consent or launch.
type OfficialOffer struct {
	feed *OfficialFeed
	floor string
	a Accepted
}

func (o OfficialOffer) Version() string { return o.a.Version() }
func (o OfficialOffer) RequiredNotice() bool { return o.a.Required() }

func (f *OfficialFeed) exact(ctx context.Context, tag, installed string) (Accepted,error) {
	v,valid:=version(tag); floor,floorOK:=version(installed)
	if !valid || !floorOK || !newer(v,floor) { return Accepted{},ErrOfficialOfferChanged }
	ctx,cancel:=context.WithTimeout(ctx,30*time.Second)
	defer cancel()
	exact,present,err:=f.get(ctx,apiRoot+"/tags/"+tag,releaseListLimit,false)
	if err!=nil { return Accepted{},err }
	if !present { return Accepted{},ErrOfficialOfferChanged }
	wrapped:=make([]byte,0,len(exact)+2)
	wrapped=append(wrapped,'[')
	wrapped=append(wrapped,exact...)
	wrapped=append(wrapped,']')
	selected,ok,err:=SelectRelease(wrapped,installed)
	if err!=nil || !ok || selected.Tag!=tag {
		return Accepted{},ErrOfficialOfferChanged
	}
	raw,present,err:=f.asset(ctx,tag,manifestFile,manifestMax,false)
	if err!=nil { return Accepted{},err }
	if !present { return Accepted{},ErrOfficialOfferChanged }
	sig,present,err:=f.asset(ctx,tag,signatureFile,signatureBytes,true)
	if err!=nil { return Accepted{},err }
	if !present { return Accepted{},ErrOfficialOfferChanged }
	verified,err:=Verify(tag,installed,raw,sig,f.pinned)
	if err!=nil { return Accepted{},err }
	var fields struct{ Assets []struct{ Name string `json:"name"`; Size int64 `json:"size"` } `json:"assets"` }
	if err:=json.Unmarshal(exact,&fields);err!=nil { return Accepted{},ErrOfficialOfferChanged }
	for _,asset:=range fields.Assets {
		if asset.Name==archiveName(tag) && asset.Size==verified.info.Size { return verified,nil }
	}
	return Accepted{},ErrOfficialOfferChanged
}

// Discover returns a signed offer for display; it never tries to install it.
func (f *OfficialFeed) Discover(ctx context.Context, installed string) (OfficialOffer,bool,error) {
	if v,valid:=version(installed); !valid || newer(releaseOrder{1,3,1,0},v) {
		return OfficialOffer{},false,errors.New("unrecognized installed WebView2 track")
	}
	if ctx==nil { return OfficialOffer{},false,ErrOfficialFeedUnavailable }
	ctx,cancel:=context.WithTimeout(ctx,45*time.Second)
	defer cancel()
	raw,present,err:=f.get(ctx,apiRoot+"?per_page=30",releaseListLimit,false)
	if err!=nil { return OfficialOffer{},false,err }
	if !present { return OfficialOffer{},false,ErrOfficialFeedUnavailable }
	o,ok,err:=SelectRelease(raw,installed)
	if err!=nil || !ok { return OfficialOffer{},false,err }
	a,err:=f.exact(ctx,o.Tag,installed)
	if err!=nil { return OfficialOffer{},false,err }
	return OfficialOffer{feed:f,floor:installed,a:a},true,nil
}

// Download obtains authenticated bytes only after the caller makes a
// separate decision. A withdrawn/replaced offer fails before or after data
// transfer. No browser path, profiles, preferences, or commit are involved.
func (f *OfficialFeed) Download(ctx context.Context, o OfficialOffer) ([]byte,error) {
	if ctx==nil || o.feed!=f || !o.a.verified { return nil,ErrOfficialOfferChanged }
	check:=func() error {
		a,err:=f.exact(ctx,o.a.Version(),o.floor)
		if err!=nil { return err }
		if a.info!=o.a.info { return ErrOfficialOfferChanged }
		return nil
	}
	if err:=check();err!=nil { return nil,err }
	z,present,err:=f.asset(ctx,o.a.Version(),o.a.info.Archive,o.a.info.Size,true)
	if err!=nil { return nil,err }
	if !present { return nil,ErrOfficialOfferChanged }
	if _,err:=o.a.ReadExecutable(bytes.NewReader(z));err!=nil { return nil,err }
	if err:=check();err!=nil { return nil,err }
	return z,nil
}
