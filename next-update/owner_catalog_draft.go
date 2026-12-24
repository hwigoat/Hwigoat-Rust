package nextupdate

import (
	"encoding/json"
	"errors"
	"strings"
)

// OwnerBetaComponent is data accepted by the offline owner authoring tool.
// It has no install location, executable name, URL, or arguments.
type OwnerBetaComponent struct {
	Kind string
	Revision uint64
	ABI uint32
	Size int64
	SHA256 string
}

// BuildOwnerBetaCatalogDraft serializes an UNSIGNED preview with the exact beta
// verifier schema. It is not authorization. Do not pass an authoring plan,
// dependency list or cohort metadata to a client as release policy.
func BuildOwnerBetaCatalogDraft(tag string, sequence uint64, updaterABI uint32, items []OwnerBetaComponent) ([]byte,error) {
	bad:=errors.New("invalid beta catalog draft")
	base:=strings.TrimSuffix(tag,"_pb")
	order,ok:=version(base)
	if base==tag || !ok || newer(releaseOrder{1,3,2,0},order) || sequence==0 || updaterABI==0 || len(items)<1 || len(items)>3 {
		return nil,bad
	}
	seen:=map[string]bool{}
	c:=betaCatalog{Schema:1,Channel:betaCatalogChannel,Tag:tag,Sequence:sequence,MinimumUpdaterABI:updaterABI}
	var total int64
	for _,v:=range items{
		switch v.Kind{case "browser","media","renderer":default:return nil,bad}
		if seen[v.Kind] || v.Revision==0 || v.ABI==0 || v.Size<=0 || v.Size>betaComponentLimit || !betaDigest(v.SHA256){return nil,bad}
		seen[v.Kind]=true
		total+=v.Size
		c.Components=append(c.Components,betaComponent{v.Kind,v.Revision,v.ABI,v.Size,v.SHA256})
	}
	if !seen["browser"] || total>128<<20 {return nil,bad}
	return json.Marshal(c)
}
