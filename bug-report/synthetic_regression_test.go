package main

import(
 "bytes"
 "crypto/sha256"
 "encoding/json"
 "fmt"
 "os"
 "path/filepath"
 "strings"
 "testing"
)

// Synthetic-only receipt fixture. No real issue ID, submission, customer
// data, or actual reported product defect is simulated as production fact.
func TestNativeReportReceiptAndRegressionDraft(t *testing.T){
 dir:=os.Getenv("HWIGOAT_SYNTHETIC_REPORT_FIXTURES")
 if dir==""{t.Skip("needs actual Windows native report smoke output")}
 reviewed,err:=prepare(input{Version:"1.3.1d",Platform:"windows-x64",Component:"updater",ErrorCode:"FILE_INTEGRITY_FAILURE"})
 if err!=nil{t.Fatal(err)}
 exactTitle:="[HWIGOAT 1.3.1d] FILE_INTEGRITY_FAILURE"
 exactBody:=fmt.Sprintf("버전: 1.3.1d\n플랫폼: windows-x64\n구성 요소: updater\n오류: FILE_INTEGRITY_FAILURE\n진단 이벤트: 포함하지 않음\n중복 분류 키: %s\n분류: integrity / high\n\n공유 전 검토용 초안이며 아직 전송하지 않았습니다.",reviewed.Fingerprint)
 type syntheticReceipt struct{Kind string;ApprovedFixture bool `json:"approved_fixture"`;Draft string}
 type receipt struct{ID string;Group string;Stage string}
 ids:=map[string]bool{}
 groups:=map[string]int{}
 var accepted []receipt
 ingest:=func(id string,r syntheticReceipt){
  t.Helper()
  if !strings.HasPrefix(id,"SYNTHETIC-UI-")||r.Kind!="synthetic-ui-fixture"||!r.ApprovedFixture||r.Draft!=exactTitle+"\n\n"+exactBody{t.Fatal("native synthetic receipt did not match exact approved draft")}
  if ids[id]{return}
  ids[id]=true;groups[reviewed.Fingerprint]++
  accepted=append(accepted,receipt{id,reviewed.Fingerprint,"fixture-received"})
 }
 for _,mode:=range []string{"compat","native"}{
  path:=filepath.Join(dir,mode+".report.json")
  raw,e:=os.ReadFile(path);if e!=nil||len(raw)>4096{t.Fatal("expected bounded actual native smoke receipt",e)}
  dec:=json.NewDecoder(bytes.NewReader(raw));dec.DisallowUnknownFields()
  var r syntheticReceipt
  if e=dec.Decode(&r);e!=nil{t.Fatal(e)}
  id:="SYNTHETIC-UI-"+strings.ToUpper(mode)+"-001"
  ingest(id,r);ingest(id,r) // same receipt retry must not create a new record
 }
 if len(accepted)!=2||len(groups)!=1||groups[reviewed.Fingerprint]!=2{t.Fatal("synthetic reports not deduplicated")}
 type plan struct {
  Kind string
  Fingerprint string
  ReceiptCount int
  Status string
  Reproduction string
  Expected string
  TestSelector string
  Release string
 }
 regression:=plan{"synthetic-test-only",reviewed.Fingerprint,2,"regression-draft","toy size-only mock accepts a same-length modified byte slice","exact digest rejects mutation","TestNativeReportReceiptAndRegressionDraft","not-requested"}
 // Deliberately weak matcher lives only in the test body; it isn't a
 // characterization or reproduction of the real updater implementation.
 inputBytes:=[]byte("fixture-local-bytes")
 corrupt:=bytes.Clone(inputBytes);corrupt[0]^=1
 mockBug:=func(b []byte)bool{return len(b)==len(inputBytes)}
 strict:=func(b []byte)bool{return sha256.Sum256(b)==sha256.Sum256(inputBytes)}
 if !mockBug(corrupt)||!strict(inputBytes)||strict(corrupt){t.Fatal("synthetic regression fixture failed")}
 regression.Status="synthetic-regression-tests-passed"
 evidence,_:=json.Marshal(struct{Receipts []receipt;Groups map[string]int;Regression plan}{accepted,groups,regression})
 t.Log("Synthetic-only proof (no real receipt, defect, fix, release): "+string(evidence))
}
