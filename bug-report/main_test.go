package main
import("bytes";"encoding/json";"os";"os/exec";"path/filepath";"runtime";"testing")
func TestActualReportEntry(t *testing.T){
 dir:=t.TempDir()
 name:="report-preview";if runtime.GOOS=="windows"{name+=".exe"}
 bin:=filepath.Join(dir,name)
 if out,e:=exec.Command("go","build","-o",bin,".").CombinedOutput();e!=nil{t.Fatal(e,string(out))}
 call:=func(want bool,args ...string)[]byte{
  t.Helper();c:=exec.Command(bin,args...);var errout bytes.Buffer;c.Stderr=&errout
  b,e:=c.Output();if (e==nil)!=want{t.Fatal(args[0],e,errout.String())};if !want&&len(b)!=0{t.Fatal("refusal returned output")};return b
 }
 put:=func(name string,b []byte)string{
  t.Helper();p:=filepath.Join(dir,name);if e:=os.WriteFile(p,b,0600);e!=nil{t.Fatal(e)};return p
 }
 js:=func(name string,v any)string{t.Helper();b,e:=json.Marshal(v);if e!=nil{t.Fatal(e)};return put(name,b)}
 secrets:=[]string{"https://example.invalid/private/session","Authorization: Bearer DEMO-SECRET","C:\\Users\\ExampleUser\\profile.json","person@example.invalid","chat: PRIVATE CHAT","<script>alert(1)</script>","UPDATE_SIGNATURE_INVALID account=private"}
 raw:=input{Version:"1.3.1d",Platform:"windows-x64",Component:"updater",ErrorCode:"FILE_INTEGRITY_FAILURE",DiagnosticExcerpt:"DOWNLOAD_FAILED\n"+secrets[0]+"\n"+secrets[1]+"\n"+secrets[2]+"\n"+secrets[3]+"\n"+secrets[4]+"\n"+secrets[5]+"\n"+secrets[6]+"\nNETWORK_UNAVAILABLE\nNETWORK_UNAVAILABLE"}
 output:=call(true,"prepare",js("input.json",raw))
 var r report;if e:=json.Unmarshal(output,&r);e!=nil{t.Fatal(e)}
 if len(r.DiagnosticEvents)!=0||r.Category!="integrity"||r.Priority!="high"{t.Fatal("default not private")}
 raw.IncludeDiagnostics=true
 output=call(true,"prepare",js("input.json",raw))
 if e:=json.Unmarshal(output,&r);e!=nil{t.Fatal(e)}
 if len(r.DiagnosticEvents)!=2||r.DiagnosticEvents[0]!="DOWNLOAD_FAILED"||r.DiagnosticEvents[1]!="NETWORK_UNAVAILABLE"{t.Fatal("diagnostic whitelist failed",r)}
 f:=put("report.json",output)
 h,e:=digest(r);if e!=nil{t.Fatal(e)}
 html:=call(true,"review",f)
 if !bytes.Contains(html,[]byte(h))||!bytes.Contains(html,[]byte("전송 전 검토"))||bytes.Contains(html,[]byte("<script")){t.Fatal("review output not safe")}
 call(false,"draft",f,h,"cancel");call(false,"draft",f,"bad","approve-reviewed")
 body:=call(true,"draft",f,h,"approve-reviewed")
 for _,s:=range secrets{for _,b:=range [][]byte{output,html,body}{if bytes.Contains(b,[]byte(s)){t.Fatal("private data leaked",s)}}}
 if !bytes.Contains(body,[]byte("awaiting-user-submission")){t.Fatal("misleading submission state")}
 triageMeta:=call(true,"owner-triage",f)
 if !bytes.Contains(triageMeta,[]byte("not-submitted"))||!bytes.Contains(triageMeta,[]byte("hwigoat:v1:1.3.1d:windows-x64:updater:FILE_INTEGRITY_FAILURE")){t.Fatal("owner triage receipt/fingerprint incorrect")}
 tampered:=r;tampered.DiagnosticEvents=append(tampered.DiagnosticEvents,"private-token")
 call(false,"review",js("tampered.json",tampered))
 tampered=r;tampered.ErrorCode="APP_LAUNCH_BLOCKED";tampered.Category,tampered.Priority=triage(tampered.ErrorCode);tampered.Fingerprint=group(tampered.Version,tampered.Platform,tampered.Component,tampered.ErrorCode)
 call(false,"draft",js("changed.json",tampered),h,"approve-reviewed")
 raw.Version="1.3.1d;token";call(false,"prepare",js("bad-version.json",raw))
 raw.Version="1.3.1d";raw.Platform="user-private";call(false,"prepare",js("bad-platform.json",raw))
 call(false,"prepare",put("unknown.json",[]byte("{\"Version\":\"1.3.1d\",\"account\":\"DEMO\"}")))
}
