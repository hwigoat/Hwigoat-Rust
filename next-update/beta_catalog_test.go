package nextupdate

import (
 "bytes"
 "crypto/ed25519"
 "crypto/rand"
 "crypto/sha256"
 "encoding/base64"
 "encoding/hex"
 "encoding/json"
 "testing"
)
func TestBetaCatalogBoundaries(t *testing.T){
 pub,priv,_:=ed25519.GenerateKey(rand.Reader)
 data:=[]byte("local inert beta fixture")
 sum:=sha256.Sum256(data)
 item:=betaComponent{"browser",1,2,int64(len(data)),hex.EncodeToString(sum[:])}
 good:=betaCatalog{1,betaCatalogChannel,"1.3.2_pb",10,1,[]betaComponent{item}}
 offer:=func(c betaCatalog, domain string, prior uint64, floors map[string]BetaComponentFloor)(BetaCatalogAccepted,error){
   raw,_:=json.Marshal(c)
   sig:=ed25519.Sign(priv,append([]byte(domain),raw...))
   return VerifyBetaCatalog("1.3.2_pb",raw,[]byte(base64.StdEncoding.EncodeToString(sig)),pub,1,map[string]uint32{"browser":2,"media":1},prior,floors)
 }
 a,err:=offer(good,betaCatalogDomain,9,nil)
 if err!=nil || a.Sequence()!=10 || a.Tag()!="1.3.2_pb"{t.Fatalf("valid catalog: %v",err)}
 b,err:=a.ReadComponent("browser",bytes.NewReader(data));if err!=nil || !bytes.Equal(b,data){t.Fatal("exact fixture refused",err)}
 for _,item:=range []struct{name string; input []byte}{{"browser",append(append([]byte{},data...),0)},{"browser",[]byte("tampered")},{"renderer",data}}{
  if _,e:=a.ReadComponent(item.name,bytes.NewReader(item.input));e==nil {t.Fatal("unauthorized bytes accepted")}
 }
 if _,e:=(BetaCatalogAccepted{}).ReadComponent("browser",bytes.NewReader(data));e==nil{t.Fatal("zero value authorized")}
 if _,e:=offer(good,domain,9,nil);e==nil {t.Fatal("stable signature domain accepted")}
 c:=good
 media:=item;media.Kind="media";media.ABI=1
 c.Components=append(append([]betaComponent(nil),good.Components...),media)
 if a,e:=offer(c,betaCatalogDomain,9,nil);e!=nil {t.Fatal("compatible typed media refused",e)} else if _,e=a.ReadComponent("media",bytes.NewReader(data));e!=nil{t.Fatal("media bytes refused",e)}
 raw,_:=json.Marshal(good)
 other,_,_:=ed25519.GenerateKey(rand.Reader)
 sig:=ed25519.Sign(priv,append([]byte(betaCatalogDomain),raw...))
 if _,e:=VerifyBetaCatalog("1.3.2_pb",raw,[]byte(base64.StdEncoding.EncodeToString(sig)),other,1,map[string]uint32{"browser":2},9,nil);e==nil{t.Fatal("untrusted beta signer accepted")}
 if _,e:=offer(good,betaCatalogDomain,10,nil);e==nil {t.Fatal("sequence replay accepted")}
 if _,e:=offer(good,betaCatalogDomain,9,map[string]BetaComponentFloor{"browser":{2,item.SHA256}});e==nil{t.Fatal("revision rollback accepted")}
 if _,e:=offer(good,betaCatalogDomain,9,map[string]BetaComponentFloor{"browser":{1,"wrong"}});e==nil{t.Fatal("same revision replacement accepted")}
 if _,e:=offer(good,betaCatalogDomain,9,map[string]BetaComponentFloor{"media":{1,item.SHA256}});e==nil{t.Fatal("implicit removal accepted")}
 for _,edit:=range []func(*betaCatalog){
   func(c *betaCatalog){c.MinimumUpdaterABI=2},
   func(c *betaCatalog){c.Tag="1.3.2"},
   func(c *betaCatalog){c.Components=append(c.Components,c.Components[0])},
   func(c *betaCatalog){c.Components[0].Kind="updater"},
   func(c *betaCatalog){c.Components[0].Kind="../browser"},
   func(c *betaCatalog){c.Components[0].ABI=999},
   func(c *betaCatalog){c.Components[0].Size=betaComponentLimit+1},
   func(c *betaCatalog){c.Channel=channel},
 }{
   c:=good;c.Components=append([]betaComponent(nil),good.Components...);edit(&c)
   if _,e:=offer(c,betaCatalogDomain,9,nil);e==nil{t.Fatal("invalid catalog accepted",c)}
 }
}
