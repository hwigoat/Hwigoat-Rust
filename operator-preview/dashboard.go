package main

import (
	"html/template"
	"io"
	"sort"
	"time"
)

type dashboardView struct {
	Access string
	MaintenanceStatus string
	Maintenance *maintenance
	Plans []*plan
	Events int
	Head string
	RecoveryTarget uint64
}

var dashboardTemplate=template.Must(template.New("dashboard").Funcs(template.FuncMap{
	"timestamp":func(unix int64)string{return time.Unix(unix,0).UTC().Format("2006-01-02 15:04 UTC")},
	"shortHash":func(s string)string{if len(s)>16{return s[:16]+"…"};return s},
}).Parse(`
<!doctype html><html lang="ko"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>휘고트 시스템 운영 콘솔 · 시제품</title>
<style>
:root{color-scheme:dark;font-family:system-ui,sans-serif;background:#0c111c;color:#e8eefb}body{max-width:1050px;margin:auto;padding:1.5rem}header{border-bottom:1px solid #354158;padding-bottom:1rem}h1,h2{margin:.35em 0}.label{letter-spacing:.15em;color:#b1d9fc;font-size:.78rem}.panel{border:1px solid #354158;margin:.8rem 0;border-radius:14px;padding:1rem;background:#141d30}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(245px,1fr));gap:.75rem}.muted{color:#bbc8dd}.disabled{opacity:.68}button{font:inherit;background:#253044;border:1px solid #65718b;border-radius:6px;padding:.45rem .6rem;color:#dee5ee}a{color:#a1d7ff}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:.55em;border-bottom:1px solid #354158}code{overflow-wrap:anywhere}.table{overflow-x:auto}.badge{display:inline-block;background:#283955;border-radius:999px;padding:.2rem .5rem;font-size:.9em}
</style></head><body>
<header><p class="label">HWIGOAT · OPERATOR</p><h1>시스템 운영 콘솔</h1><p class="muted">오프라인 검토용 스냅샷. 이 화면에서 사용자의 앱이나 PC를 제어하지 않습니다.</p></header>
<main>
<section class="grid" aria-label="관리 메뉴">
<div class="panel"><h2>시스템과 배포</h2><p>운영 위임: {{.Access}}<br>검증된 이력: {{.Events}}건</p><a href="#releases">모듈과 배포 단계 보기</a></div>
<div class="panel"><h2>앱 점검·종료 정책</h2><p>휘고트 브라우저 공개 베타에 한정합니다. 실행 제한·정상 종료는 제품에 아직 연결되지 않았습니다.</p><a href="#maintenance">점검 계획 보기</a></div>
<div class="panel disabled"><h2>기기 관리 · PC 종료</h2><p>기기 소유자 등록 및 OS 관리자 동의 필요 · 연결되지 않음</p><button type="button" disabled>기기 전원 제어 미지원</button></div>
</section>
<section class="panel" id="releases"><h2>모듈 카탈로그</h2>
{{range .Plans}}<article><h3>{{.Draft.Tag}} · #{{.Draft.Sequence}} <span class="badge">{{.Phase}} / {{.Percent}}%</span></h3>
<p class="muted">최소 업데이터 ABI {{.Draft.UpdaterABI}}</p>
<div class="table"><table><thead><tr><th>종류</th><th>리비전</th><th>ABI</th><th>크기</th><th>SHA-256</th><th>의존 관계</th></tr></thead><tbody>
{{range .Draft.Components}}<tr><td>{{.Kind}}</td><td>{{.Revision}}</td><td>{{.ABI}}</td><td>{{.Size}} B</td><td><code title="{{.SHA256}}">{{shortHash .SHA256}}</code></td><td>{{range .Requires}}{{.Kind}} (ABI {{.ABI}}, ≥ {{.MinRevision}}) {{else}}없음{{end}}</td></tr>{{end}}
</tbody></table></div></article>{{else}}<p>등록한 후보가 없습니다.</p>{{end}}
{{if .RecoveryTarget}}<p>복구 계획 대상: #{{.RecoveryTarget}} · 실제 복구 미실행</p>{{end}}</section>
<section class="panel" id="maintenance"><h2>앱 점검 계획</h2><p>{{.MaintenanceStatus}}</p>
{{with .Maintenance}}<dl><dt>앱 범위</dt><dd>{{.Scope}}</dd><dt>최소 배포 태그</dt><dd>{{.MinimumTag}}</dd><dt>시작 및 만료</dt><dd>{{timestamp .Effective}} → {{timestamp .Expires}}</dd></dl>{{else}}<p>예약된 점검 계획이 없습니다.</p>{{end}}
<details><summary>초안 작성 방법</summary><p>별도 운영 CLI에서 <code>maintenance</code> 또는 <code>clear-maintenance</code>를 준비하고, 허용된 운영자 키로 서명한 후 장부에 추가합니다. 이 화면엔 비밀키를 입력할 수 없습니다.</p></details></section>
</main>
<footer><p class="muted">장부 해시 <code>{{.Head}}</code> · 실시간 헬스 데이터 없음</p></footer>
</body></html>
`))

func renderDashboard(w io.Writer,s *state,now int64,count int)error{
	v:=dashboardView{Access:access(s,now),MaintenanceStatus:maintenancePreview(s,now),Maintenance:s.Maintenance,Events:count,Head:s.Head,RecoveryTarget:s.RecoveryTarget}
	for _,p:=range s.Plans{v.Plans=append(v.Plans,p)}
	sort.Slice(v.Plans,func(i,j int)bool{return v.Plans[i].Draft.Sequence>v.Plans[j].Draft.Sequence})
	return dashboardTemplate.Execute(w,v)
}
