# SF Ops — Configuration Management
## Product requirements, UX specification and engineering handoff
Version 1.0 · 21 December 2026 · Draft for implementation review
Repository: https://github.com/nardo-kong/SF-Admin

## 1. Scope and product decisions

將 SF Ops 從單次 Permission Excel export 工具升級為可擴展的 SuccessFactors configuration management platform。以功能為第一層、configuration type 為第二層、component 為第三層。Permission 是本期唯一可用 type；EC (Employee Central) 及其他模組只預留擴展接口，不製造假功能。三大功能為 Generation、Comparison、Cleanup。Permission Workbook 是一個整體交付物，允許選擇其中部分 components，但不再將各 component 作為主導航頁。

保留原有 Chatbox、chat sessions、收起／展開、原有 API 及功能；本期不新增 AI intent、tool、card 或 chatbot workflow。新功能全部可獨立於 chat session 操作。不要刪除既有代碼或破壞既有 chat 行為。UI 採用原有英文介面、dark zinc / violet 色系。本文中文為開發說明。

本期包含：即時／一次性／週期性生成、不可變歷史版本、下載、跨版本差異、單一用戶歷史權限比較、冗餘 role/group 清理、刪除審計、group 恢復。非本期：EC 真實抓取、跨 tenant 比較、role restore、AI 功能、通用配置回滾、任意權限修改。

## 2. Repository baseline（已查閱 main 分支）

| Existing file | Observed capability | Implementation direction |
|---|---|---|
| web/src/App.tsx | Home、Permission 下 Role Settings / Group / Role assignment；左右可收起面板 | 修改 mainView 與導航；保留 Assistant |
| web/src/RoleAssignmentPage.tsx | 由 App 的 role view 使用 | 重用 role matrix table，核實名稱與實際數據語義 |
| web/src/GroupPermissionPage.tsx | Group view | 重用 group table / export parsing |
| web/src/App.tsx WorksheetTablePage | Role assignment view 明確使用 EMPTY_TABLE_DATA，註明尚待 query | 不可當作已完成 user-role extraction |
| web/src/api.ts | auth、chat sessions、workplace exports、group / matrix exports | 新增獨立 configuration API client |
| app/main.py | FastAPI、cookie session auth、session-scoped export endpoints、file downloads | 新 router/service，保持 legacy routes |
| app/job_progress.py | session ID 進度 set/get/clear | 新 persistent job model，不依賴 chat session |
| app/export_context.py | local exports、latest pointers、JSON、digest tools | 保留 legacy，新增明確 snapshot registry |
| app/export_derived.py | group / RBP digest 與 similarity audit | 可重用分析輔助，不將 similarity 當作精確 diff |
| sf_permission_export.py | group metadata、expanded/static members、Excel writer、export runner | 抽取 adapter，驗證完整 membership 與 definition |
| sf_rbp_matrix_export.py | role discovery、permission extraction、matrix Excel writer、export runner | 重用 extraction，保留 stable IDs、原始 permission semantics |

來源：上述倉庫 main 下相應檔案；本文件不是全量代碼審計。Cursor 開工前記錄 git SHA，閱讀完整檔案、requirements、Docker 配置、認證及持久化路徑，確認現有測試及實際 SF API capabilities。不要假設已存在 scheduler、snapshot DB、完整 user assignment、delete 或 restore API。

## 3. Navigation and layout

保留 header “SuccessFactors Administration Console”（可在後續品牌更新為 SF Ops）、左側約 224px sidebar、右側現有約 416px Assistant panel、中央 flex workspace。兩側均可獨立收起。移除 Permission accordion 及三個舊主導航入口；舊組件保留並嵌入新頁面。主導航：Home / Configuration Generation / Configuration Comparison / Configuration Cleanup。Home 提供三個入口、最近成功版本、最近 job 狀態；不加入無用 dashboard KPI。

所有三頁頂部使用一致 Configuration Type selector：Permission（available）、EC（Coming soon，disabled）。切換 type 清空不相容的選擇。不要用同一套 components 強行套用不同 operation；由 registry 提供 supported components/actions。中央區域可垂直捲動，表格可橫向捲動，避免遮擋 Assistant。小屏沿用原有 responsive 行為。保留 keyboard focus、loading、empty、error、disabled states。

## 4. Configuration Generation

### 4.1 Page structure

Header: Configuration Generation；右側主按鈕 Generate Configuration。Type selector 下方 tabs: Versions / Scheduled Jobs。預設 Versions，顯示 Permission 歷史。

```
Configuration Generation                         [Generate Configuration]
Configuration Type [ Permission v ]
[Versions] [Scheduled Jobs]
Version | Components | Captured at | Trigger | Status | Actions
v003    | All (3)    | 21 Dec 09:00| Schedule| Ready  | View / Download
v002    | All (3)    | 14 Dec 09:00| Schedule| Ready  | View / Download
```

Version table 顯示 version ID、scope、capture start/end 或完成時間（明確標籤）、trigger、creator、狀態；可 filter、排序、分頁。View 開啟版本詳情（metadata、components tabs、只讀現有 table、download）。Compare action 跳轉 Comparison 並預選版本。只允許完整成功版本進入比較；失敗 job 在 job history 顯示，不冒充版本。

### 4.2 Generation dialog / wizard

Step 1 Select Configuration：Type + Components。Permission components：Role Settings（role definitions + permission entries）、Group（group definitions + membership / criteria）、Role Assignment（role grant/target relationships，及可驗證 user-role membership）。預設 Select all；允許任意非空 subset；每個 component 顯示描述。Role Assignment 的實際 SF 語義必須先驗證，不能用 role matrix 代替。若 extraction 不可用，清楚標記 disabled / unsupported，不生成假數據。

Step 2 Execution：Run now / Schedule once / Recurring job。Once 顯示 date/time/time zone；Recurring 顯示 Daily / Weekly(day) / Monthly(day)、time、IANA timezone。Job name 可編輯，預設 Permission Configuration。預設 timezone 建議 Asia/Hong_Kong（可改）。Monthly 29–31 在沒有該日月份跳過並顯示說明（建議政策）。顯示 next run preview。通知 email 不是本期必要功能，除非現有 infrastructure 已支持且獲確認。

Step 3 Review & Run：顯示 tenant、type、components、schedule、版本策略。按 Generate Now / Create Schedule。即時生成後返回 job progress；不阻塞 UI；成功後新增版本。排程建立不等於生成成功。

### 4.3 Workbook contract

一次 job 產生一份 Permission XLSX，按選定 components 組成 worksheets；重用既有 template_workbook.xlsx、SAP workbook 樣式及現有 writer，先核實 sheet 名稱與欄位，不任意改變業務格式。附 Metadata sheet 記錄 version、scope、tenant、capture interval、schema version。另保存結構化 JSON（或 normalized tables）及必要 raw payload；不能只保存 Excel。相同內容的成功執行仍產生新版本；不覆蓋舊版本。下載必須對應固定 version，不能指向 mutable latest pointer。

### 4.4 Scheduled Jobs

Columns: Name / Type / Components / Schedule / Time Zone / Next Run / Last Run / Status / Actions。Actions: View history、Edit、Pause/Resume、Run now、Delete schedule（只移除未來排程，不刪歷史）。一次性 job 執行後 Completed。每次 execution 有獨立 job ID。失敗可 Retry，保留原失敗記錄。避免同一 schedule 重複觸發；同 tenant/type 並發策略建議 queue，避免 SF 限流。重啟後恢復 schedule；missed recurring runs 建議合併至一次補跑並記錄 missed 次數，待 PM 確認。

## 5. Configuration Comparison

### 5.1 Page layout and flow

```
Configuration Comparison
Configuration Type [Permission v]
Previous version [v002 v]     Latest / target version [v003 v]
Comparison scope [Configuration | User permissions]
Components [x Role Settings] [x Group] [x Role Assignment]
                                      [Compare]
Added 18 | Removed 6 | Modified 12 | Unchanged 240
[All changes v] [Search...]                      [Download Excel]
Component | Object | Field | Previous | Target | Change type
```

預設選最新兩個成功且相容的版本（同 tenant/type），亦允許任意兩個歷史版本；禁止同版本。版本列表顯示日期、scope。Previous / Target 明確方向；若逆序選擇提示而不靜默調換。只比較兩版本均完整捕獲的 components，缺失 scope 顯示 Not captured / Not comparable，不得當成 Removed。若沒有兩個相容版本，顯示 empty state 及 Generate link。版本 ID 在 compare submit 時固定，不能在後台新增版本後自動改變。

### 5.2 Configuration comparison

按 stable SF IDs 匹配 objects，名稱改變視為 Modified。新增、移除、修改、不變；逐欄或逐 permission entry 比較。Group 比較 definition、criteria、membership；Role Settings 比較 permissions 與 flags；Role Assignment 比較 grant/target relationships 和可取得的 user assignments。集合排序差異不算變更；null、false、missing、empty 不可混同。忽略純 export metadata，保留真正業務變更。顯示 summary count 的計數單位（建議 changed entries），可 filter component、change type、object、keyword，預設 changes only。展開 row 查看詳細 previous/target。完整結果以 XLSX 下載（Summary、Changes、Metadata，必要時按 component 分 sheet）。

### 5.3 User permission comparison（不經 Chatbox）

選 User permissions scope 後顯示 User search（ID / username / display name），以選定兩個 snapshots 的 user index 搜尋，重名顯示 ID。選定 user 後列出兩版本 roles 的 union，顯示 Added / Removed / Retained。允許多選、Select all，按 Compare。結果顯示 role assignment changes、role permission changes、grant/target scope changes（如數據支持）。不要將 role permission definition 直接宣稱為用戶 effective permission；若未能解析動態 group、target population 或其他授權條件，明確標示 coverage limitation。結果可直接在中央表格查看及下載 XLSX。歷史 user 不存在於最新版本仍可選；若缺少 user-role coverage 則阻止或標示不可比較，不用 live data 填補歷史。

## 6. Configuration Cleanup

### 6.1 Page layout

```
Configuration Cleanup
Configuration Type [Permission v]
[Search] [Deletion History]
Object type [Permission Group v]                  [Search]
Criteria: all members inactive AND no role references
Last scanned: ... | Candidates: 3
[ ] Name | ID | Status | Active/Total | Role references | Details
[ ] ...
                                     [Delete selected (0)]
```

Permission cleanup 支持 Permission Role / Permission Group（不是 Role Assignment）。Search 必須查詢 live SF 或有明確 freshness 的資料後再 live revalidate；歷史 snapshot 不能作唯一刪除依據。結果只列 eligible candidates；另可顯示 excluded/unknown 數量與原因。可勾選、全選當前結果（跨頁選擇需明確提示）、查看詳細 evidence。預設無選擇。Delete button 僅有選中且具權限時啟用。

### 6.2 Eligibility contract

Group: 所有成員均 inactive 且沒有任何 permission role 引用（包括 grant/target 及其他可查依賴）。完整解析 static/dynamic membership；unknown、partial、pagination error、未能確認 reference 一律不 eligible。空 group 是否符合待業務確認；預設不自動列入。動態 group 未來可能匹配新 active users，需顯示 criteria，若不能安全驗證則排除。

Role: 原需求為 inactive role。先核實 SF 是否提供可用的 inactive 狀態及其語義；不可自行以 0 active users 替代。刪除前驗證 dependencies、protected/system roles 及 tenant 權限。未確認的判斷規則不得啟用 destructive action。

### 6.3 Delete workflow

Search → Select → Review dialog（名稱、ID、原因、風險、tenant、可恢復性）→ explicit Confirm → server-side live revalidation → archive → delete → verify → result。Group 必須先持久化完整可恢復 definition，包含 criteria/pools、static member IDs、metadata、必要 dependencies；archive 失敗禁止刪除。Role 保存 audit record，沒有 restore action。每項獨立結果 Success / Skipped (changed) / Failed / Unknown；不宣稱跨 SF API 原子交易。timeout 後先查實際狀態，不盲目 retry。所有操作保留 operator、timestamp、reason、request ID、before evidence、SF response（redacted）。

### 6.4 Deletion History and Restore

History table: Deleted at / Object type / Name / Original ID / Operator / Result / Restore status / Actions。可 filter type/date/status；View details 展示 evidence 與 archive metadata。Group 成功刪除且 archive 可用時顯示 Restore。按 Restore → preview definition、確認 tenant/name collision/ID conflict、依賴有效性 → confirm → recreate using supported API → read-back verification。若 SF 不允許保留原 ID，記錄 old→new ID，不宣稱完全同一物件；不自動重建 role references（刪除時本應為零）。Restore 不能覆蓋現有 group，不能重複執行；失敗保留 archive 並顯示原因。Role 僅 audit，無 Restore。恢復成功仍保留原 deletion event 及獨立 restore event。

## 7. Technical architecture

沿用 React/TypeScript frontend、FastAPI backend、既有 Python extraction / openpyxl。建議新增 app/configuration/（router, registry, models, repository, generation, comparison, cleanup, scheduler, adapters/permission），web/src/configuration/（pages, components, api, types）。名稱為建議，不要求盲目重構。registry 定義 type、components、capabilities、extractor、normalizer、workbook writer、diff strategy、cleanup handlers。EC placeholder 不需建立空 implementation。

持久化建議 SQLite（若倉庫已有合適 DB 則重用）+ immutable artifact files under persistent data directory；DB transaction 管理 metadata，temporary file + atomic rename 發布 artifact，checksum 驗證。多 worker 使用 DB lease / unique execution key；不要僅用 FastAPI in-memory background tasks 或 chat progress。scheduler 可用獨立 worker/service 或可靠 scheduler library，依部署驗證選型。Docker volume 必須涵蓋 DB/artifacts；重啟不丟失。

### 7.1 Proposed entities

- ConfigurationVersion: id, tenant_key, config_type, sequence, components, schema_version, capture_started_at, capture_finished_at, created_by, job_id, manifest, artifact_refs, checksum, status. Unique tenant/type/sequence.
- ConfigurationJob: id, tenant_key, type, components, trigger, schedule_id, actor, status, progress, stage, error_code, started_at, finished_at, version_id, idempotency_key, attempt.
- ConfigurationSchedule: id, tenant_key, name, type, components, mode, recurrence, timezone, next_run_at, enabled, credential_ref, created_by, updated_at.
- Snapshot normalized records: role, permission entry, group definition, group member, role grant/target relation, user, user-role relation; stable source IDs, coverage status and source provenance per component. Schema version and normalizer version required.
- CleanupScan: id, tenant_key, type, object_type, scanned_at, candidate evidence, expiry, operator.
- CleanupOperation / CleanupItem: operation ID, scan ID, actor, object ID, status, evidence, archive ID, timestamps, error; append-only audit events.
- GroupArchive: id, tenant_key, original_id, definition, schema_version, checksum, created_at, restore state; separate restore operation stores new ID and verification.

Tenant key must derive from verified SF API host + company ID (and environment if needed), not browser input alone. Every query and artifact access scoped to tenant and authorized principal. Store UTC timestamps, display selected timezone. Do not log credentials or full sensitive payloads. Snapshot retention initially manual policy; no auto purge without approval. Group archive retention separately governed.

### 7.2 Job lifecycle

Queued → Running → Succeeded / Failed / Cancelled (only if safely supported). Running stages: validate, extract components, normalize, write workbook, publish. Failed/partial capture must not become Ready version. Capture interval records non-atomic nature of SF API extraction; if cross-component consistency cannot be guaranteed disclose it. Progress per component; polling endpoint with backoff. Retry creates new attempt/job. Atomic publish prevents half-visible versions.

### 7.3 Authentication and scheduled execution — mandatory gate

現有 app/main.py 使用 get_cred_session / SFCredentials；需查閱 app/sf_session.py、sf_oauth.py、cookie_auth.py。Scheduled job 必須在 browser logout / server restart 後仍能使用經批准的 service credential 或 renewable authorization。不得保存明文 password、cookie 或依賴當前 chat session。若沒有安全 credential lifecycle，先交付 Run Now，將 Schedule creation 標記 unavailable 並報告 blocker；不要假裝 recurring job 可執行。SF read/write 權限分離，cleanup 需要獨立授權檢查；如果現有 auth 無角色權限模型，需設計明確 admin authorization，不能僅靠 UI button 隱藏。

## 8. Proposed API contract

Prefix /api/configurations; existing endpoints remain. Names are proposed; Cursor may adapt to repo conventions with documentation.

| Method / path | Purpose |
|---|---|
| GET /types | registry and operation capabilities |
| POST /jobs | submit immediate job, type/components; returns 202 + job ID |
| GET /jobs, GET /jobs/{id} | list/progress/result |
| GET /versions, GET /versions/{id} | immutable version metadata |
| GET /versions/{id}/components/{component} | paginated read-only data |
| GET /versions/{id}/download | authorized XLSX |
| GET/POST /schedules | list/create |
| PATCH/DELETE /schedules/{id} | edit/pause/resume/remove future schedule |
| POST /schedules/{id}/run | manual execution |
| POST /comparisons | base_version_id, target_version_id, components, optional user_id |
| GET /comparisons/{id} | summary, paginated/filterable diff |
| GET /comparisons/{id}/download | fixed comparison XLSX |
| GET /comparison-users | version pair + search |
| GET /comparison-user-roles | version pair + user ID, union roles |
| POST /cleanup/scans | live scan type/object_type |
| GET /cleanup/scans/{id} | candidates/evidence/progress |
| POST /cleanup/deletions | scan ID + selected stable IDs + confirmation/idempotency key |
| GET /cleanup/history | audit records |
| GET /cleanup/history/{id} | evidence/archive details |
| POST /cleanup/history/{id}/restore | confirmed group restore |

Comparison user request also accepts selected role IDs; backend validates scope. All lists paginated; use structured errors (code/message/details), 401/403 auth, 404 inaccessible resource, 409 stale/conflict, 422 invalid scope. Long-running operations return 202 and job/operation ID; define polling contract. No arbitrary filesystem paths from client. Existing legacy export endpoints continue working.

## 9. Delivery phases and gates

P0 — repository audit: record SHA; run existing build/tests; map real SF entities and data shapes; inspect workbook templates; prove read APIs, role assignment semantics, credential strategy, delete/restore support in authorized sandbox. Document capability matrix with evidence. No production destructive calls.

P1 — navigation/layout + registry + version storage + Permission generation Run Now. Reuse existing extraction; implement unified workbook and structured snapshot. Preserve legacy Chatbox and endpoints. Deliver real end-to-end read-only flow.

P2 — scheduling: persistent worker, credential lifecycle, timezone, recurrence, history, restart/idempotency tests. Block unavailable auth rather than fake.

P3 — configuration diff and user comparison: normalized stable keys, coverage handling, UI tables, XLSX exports. User comparison gated on real historical assignment coverage.

P4 — cleanup read-only scan + audit/archives; implement safe delete and group restore only after capability verification and explicit authorization for sandbox testing. Production write feature flag defaults off until approval. Role deletion has no restore.

P5 — integration, regression, screenshot QA, deployment/migration docs. Do not replace repository with standalone mockup. Do not push/deploy without user instruction. Report blockers and deviations; no mock data in production paths.

## 10. Acceptance criteria and test matrix

| ID | Scenario | Expected result |
|---|---|---|
| NAV-01 | Open app and navigate | Four main items; old three not in sidebar; Assistant preserved/collapsible |
| NAV-02 | Collapse either panel, narrow viewport | Workspace adapts; tables scroll; no overlapping controls |
| GEN-01 | Select all / subset / none | All default; subset accepted; none blocked |
| GEN-02 | Run twice | Two immutable versions, correct scope and downloads |
| GEN-03 | Component extraction fails | Job failed; no Ready version; clear error |
| GEN-04 | EC selection | Coming soon; no false data |
| JOB-01 | Once/daily/weekly/monthly | Correct next run in chosen timezone; invalid date blocked |
| JOB-02 | Restart worker / duplicate trigger | Persistent jobs; no duplicate execution for same occurrence |
| JOB-03 | Pause/resume/edit/delete | Future execution changes; history intact |
| JOB-04 | Expired credentials | Clear blocked/failed state; no false success |
| CMP-01 | Latest two versions | Correct fixed pair, direction and summary |
| CMP-02 | Partial scopes | Missing component not counted as removed |
| CMP-03 | Rename / reordered collection / changed flag | Rename modified; reorder unchanged; flag change detected |
| CMP-04 | Same version / different tenant | Rejected |
| CMP-05 | User role removed in target | Appears in union and result; multi-select works |
| CMP-06 | Missing historical assignment | Not comparable; no live substitution |
| CMP-07 | Download comparison | XLSX matches fixed pair and selected scope |
| CLN-01 | All inactive + zero references | Eligible only with complete evidence |
| CLN-02 | Active member / role reference / unknown | Excluded |
| CLN-03 | Candidate changes after scan | Revalidation skips deletion |
| CLN-04 | Archive fails | Group not deleted |
| CLN-05 | Mixed delete results / timeout | Per-item outcome, read-back reconciliation, audit retained |
| CLN-06 | Restore group / collision / repeat | Verified restore or explicit conflict; no overwrite or duplicate |
| CLN-07 | Role history | Audit only, no restore |
| SEC-01 | Cross-tenant IDs/downloads, unauthorized write | Denied server-side |
| REG-01 | Existing chat/export/login/logout | No regression |

Tests: unit tests for normalization/diff, eligibility, recurrence; API integration with mocked SF transport and temp DB; sandbox integration for actual SF read/write capabilities (explicit approval before write); browser E2E for workflows and screenshot review at desktop 1440×900 and 1920×1080, narrow viewport. Run existing lint/typecheck/build and backend tests. Record commands, results, screenshots, failures; do not claim tests not executed.

## 11. Decisions requiring confirmation / implementation constraints

- Exact Role Assignment definition and source entity; existing placeholder is not proof of capability.
- Inactive Role business definition and supported SF status field; empty groups policy.
- SF delete/recreate API support, dynamic group completeness, original ID restoration, protected objects.
- Approved background credentials and retention policy for sensitive snapshots/archives.
- Monthly missing-day and missed-run policies proposed above; timezone default proposed Hong Kong.
- Whether email notification is needed; deferred unless confirmed.

These are not reasons to block safe UI/read-only work. They are gates for affected functionality. Cursor should surface evidence and implement disabled states for unsupported capabilities, not silently invent semantics.

## 12. Definition of Done

Working application integrated into current repository; all three navigation flows; real supported Permission extraction; unified XLSX and immutable versions; supported scheduling; accurate diff with coverage; safe cleanup with audit and verified group restore where supported; preserved chat; tests and screenshots; migration/deployment instructions; capability matrix and outstanding blockers. Final report lists changed files, migrations, API contracts, commands, test evidence, limitations and proposed next actions. No unauthorized SF writes or deployment.
