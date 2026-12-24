package main

import(
 "bytes"
 "crypto/sha256"
 "encoding/hex"
 "encoding/json"
 "errors"
 "fmt"
 "html/template"
 "io"
 "os"
 "regexp"
 "strings"
)

const payloadMax=8192
const revision=1
var versionPattern=regexp.MustCompile("^[1-9][0-9]{0,5}\\.(0|[1-9][0-9]{0,5})\\.(0|[1-9][0-9]{0,5})[a-z]?(_dev|_pb)?$")
var codes=map[string]string{
 "UPDATE_SIGNATURE_INVALID":"업데이트 서명 검증 실패",
 "FILE_INTEGRITY_FAILURE":"파일 무결성 확인 실패",
 "CHANNEL_POLICY_INVALID":"업데이트 채널 정책 확인 실패",
 "APP_LAUNCH_BLOCKED":"실행이 제한됨",
 "NO_ACTIVE_INSTALL":"관리 중인 설치본 없음",
 "NETWORK_UNAVAILABLE":"네트워크 연결 불가",
 "DOWNLOAD_FAILED":"다운로드 실패",
 "PROFILE_LOCKED":"프로필 사용 중",
 "UPDATE_ABORTED":"업데이트 중단",
 "UNKNOWN":"원인을 분류하지 못함",
}
type input struct {
 Version string
 Platform string
 Component string
 ErrorCode string
 IncludeDiagnostics bool
 DiagnosticExcerpt string
}
type report struct {
 Schema int
 Version string
 Platform string
 Component string
 ErrorCode string
 DiagnosticEvents []string
 Status string
 Category string
 Priority string
 Fingerprint string
}
func codeAllowed(s string)bool{_,ok:=codes[s];return ok}
func fieldsValid(v,platform,component,code string)bool{
 if !versionPattern.MatchString(v)||!codeAllowed(code){return false}
 switch platform{case "windows-x64","linux-x64":default:return false}
 switch component{case "launcher","updater","browser","renderer","media","unknown":default:return false}
 return true
}
func triage(code string)(string,string){
 switch code{
 case "UPDATE_SIGNATURE_INVALID","FILE_INTEGRITY_FAILURE","CHANNEL_POLICY_INVALID":return "integrity","high"
 case "APP_LAUNCH_BLOCKED","NO_ACTIVE_INSTALL":return "launch","high"
 case "NETWORK_UNAVAILABLE","DOWNLOAD_FAILED":return "connectivity","normal"
 case "PROFILE_LOCKED","UPDATE_ABORTED":return "installation","normal"
 default:return "unclassified","needs-reproduction"
 }
}
// We deliberately do not forward arbitrary log text or guess how to detect
// all identities in it. A diagnostic excerpt contributes only standalone,
// exact words from a closed set of event identifiers. All other lines,
// including URLs, paths, tokens, chats, account names and custom messages,
// are omitted even when diagnostics are enabled.
func redacted(x input)[]string{
 result:=[]string{}
 if !x.IncludeDiagnostics{return result}
 seen:=map[string]bool{}
 for _,l:=range strings.Split(x.DiagnosticExcerpt,"\n"){
  l=strings.TrimSpace(l)
  if !codeAllowed(l)||seen[l]{continue}
  seen[l]=true;result=append(result,l)
  if len(result)==5{break}
 }
 return result
}
func prepare(x input)(report,error){
 if !fieldsValid(x.Version,x.Platform,x.Component,x.ErrorCode)||len(x.DiagnosticExcerpt)>4096{return report{},errors.New("Invalid report fields")}
 c,p:=triage(x.ErrorCode)
 return report{revision,x.Version,x.Platform,x.Component,x.ErrorCode,redacted(x),"awaiting-user-submission",c,p,group(x.Version,x.Platform,x.Component,x.ErrorCode)},nil
}
func group(v,p,c,e string)string{return "hwigoat:v1:"+v+":"+p+":"+c+":"+e}
func validated(r report)bool{
 if r.Schema!=revision||r.Status!="awaiting-user-submission"||!fieldsValid(r.Version,r.Platform,r.Component,r.ErrorCode)||len(r.DiagnosticEvents)>5||r.DiagnosticEvents==nil{return false}
 c,p:=triage(r.ErrorCode);if r.Category!=c||r.Priority!=p||r.Fingerprint!=group(r.Version,r.Platform,r.Component,r.ErrorCode){return false}
 seen:=map[string]bool{}
 for _,e:=range r.DiagnosticEvents{if !codeAllowed(e)||seen[e]{return false};seen[e]=true}
 return true
}
func canonical(r report)([]byte,error){if !validated(r){return nil,errors.New("reviewed report invalid")};return json.Marshal(r)}
func digest(r report)(string,error){
 b,e:=canonical(r);if e!=nil{return "",e}
 h:=sha256.Sum256(b);return hex.EncodeToString(h[:]),nil
}
func read(path string)([]byte,error){
 f,e:=os.Open(path);if e!=nil{return nil,e};defer f.Close()
 info,e:=f.Stat();if e!=nil||!info.Mode().IsRegular()||info.Size()>payloadMax{return nil,errors.New("expected bounded report input file")}
 b,e:=io.ReadAll(io.LimitReader(f,payloadMax+1))
 if e!=nil||len(b)>payloadMax{return nil,errors.New("report too large")}
 return b,nil
}
func decode(path string,v any)error{
 b,e:=read(path);if e!=nil{return e}
 d:=json.NewDecoder(bytes.NewReader(b));d.DisallowUnknownFields()
 if e=d.Decode(v);e!=nil{return errors.New("invalid report JSON")}
 var extra any;if d.Decode(&extra)!=io.EOF{return errors.New("unexpected trailing input")}
 return nil
}
func loadReport(path string)(report,error){
 var r report
 if e:=decode(path,&r);e!=nil{return r,e}
 if !validated(r){return r,errors.New("report fields do not match the approved schema")}
 return r,nil
}
type reviewView struct{Report report;Hash string;Description string}
var page=template.Must(template.New("review").Parse(`<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<title>휘고트 오류 보고 · 검토</title><style>
:root{color-scheme:dark;background:#101727;color:#e4e9f4;font-family:system-ui,sans-serif}body{max-width:680px;margin:auto;padding:1.4rem}section{background:#1b263d;border:1px solid #3c4b67;border-radius:12px;padding:1rem;margin:.8rem 0}dt{color:#b7d9ff}dd{margin:0 0 .75rem 0}code{overflow-wrap:anywhere}p{line-height:1.5}
</style></head><body><h1>휘고트 오류 보고</h1><p>전송 전 검토 전용입니다. 이 화면은 어떤 서버에도 연락하지 않습니다.</p>
<section><h2>공유할 내용</h2><dl><dt>버전</dt><dd>{{.Report.Version}}</dd><dt>플랫폼</dt><dd>{{.Report.Platform}}</dd><dt>구성 요소</dt><dd>{{.Report.Component}}</dd><dt>오류</dt><dd>{{.Description}} ({{.Report.ErrorCode}})</dd><dt>진단 이벤트</dt><dd>{{range .Report.DiagnosticEvents}}{{.}}<br>{{else}}포함하지 않음{{end}}</dd></dl></section>
<section><h2>개인정보 및 처리</h2><p>원본 로그, URL, 방문기록, 채팅, 토큰, 계정·개인 파일 정보는 보내지 않습니다. 추가 설명은 이 시제품이 자동으로 포함하지 않습니다.</p><p>분류: {{.Report.Category}} · 우선순위: {{.Report.Priority}}<br>상태: 사용자 직접 제출 대기</p></section>
<section><h2>검토 확인</h2><p>내용을 확인한 뒤 공유하려면 아래 확인값으로 오류 보고 초안을 내보낼 수 있습니다. 초안 내보내기는 전송이나 공개 게시가 아닙니다.</p><code>{{.Hash}}</code></section></body></html>`))
type draft struct{Title string;Body string;Status string;Fingerprint string}
func issue(r report,approved string)(draft,error){
 h,e:=digest(r);if e!=nil||h!=approved{return draft{},errors.New("review digest differs; please review this exact report first")}
 title:="[HWIGOAT "+r.Version+"] "+r.ErrorCode
 body:=fmt.Sprintf("버전: %s\n플랫폼: %s\n구성 요소: %s\n오류: %s\n진단 이벤트: %s\n중복 분류 키: %s\n\n자동 분류: %s / %s\n\n원본 로그 및 개인 정보는 포함하지 않았습니다.\n검토한 오류 보고 초안이며 아직 제출하지 않았습니다.",r.Version,r.Platform,r.Component,r.ErrorCode,strings.Join(r.DiagnosticEvents,", "),r.Fingerprint,r.Category,r.Priority)
 return draft{title,body,r.Status,r.Fingerprint},nil
}
func run(args []string,w io.Writer)error{
 if len(args)==0{return errors.New("bug-report prepare INPUT_JSON | review REPORT_JSON | draft REPORT_JSON REVIEW_DIGEST approve-reviewed")}
 switch args[0]{
 case "prepare":
  if len(args)!=2{return errors.New("prepare INPUT_JSON")}
  var x input;if e:=decode(args[1],&x);e!=nil{return e}
  r,e:=prepare(x);if e!=nil{return e}
  return json.NewEncoder(w).Encode(r)
 case "review":
  if len(args)!=2{return errors.New("review REPORT_JSON")}
  r,e:=loadReport(args[1]);if e!=nil{return e}
  h,e:=digest(r);if e!=nil{return e}
  return page.Execute(w,reviewView{r,h,codes[r.ErrorCode]})
 case "owner-triage":
  if len(args)!=2{return errors.New("owner-triage REPORT_JSON")}
  r,e:=loadReport(args[1]);if e!=nil{return e}
  return json.NewEncoder(w).Encode(struct{
    Fingerprint string
    Stage string
    Category string
    Priority string
    Receipt string
    NextStep string
    SuggestedWorkflow []string
  }{r.Fingerprint,r.Status,r.Category,r.Priority,"not-submitted","obtain an authenticated receipt after explicit user submission",[]string{"received","deduplicate","triage","reproduce","fix-in-review","verified-test","owner-approved-release","closed"}})
 case "draft":
  if len(args)!=4||args[3]!="approve-reviewed"{return errors.New("explicit review approval and matching digest required")}
  r,e:=loadReport(args[1]);if e!=nil{return e}
  d,e:=issue(r,args[2]);if e!=nil{return e}
  return json.NewEncoder(w).Encode(d)
 default:return errors.New("unknown command")
 }
}
func main(){if e:=run(os.Args[1:],os.Stdout);e!=nil{fmt.Fprintln(os.Stderr,e);os.Exit(1)}}
