# Báo cáo Day 25: SRE cho dịch vụ LLM

Họ tên: Phan Trọng Hậu · MSSV: 2A202603547 · Máy đo (CPU, số lõi, OS, Python): Intel Core i5-11300H @ 3.10GHz, 4 lõi / 8 luồng, Linux 7.2 (x86_64), Python 3.12.3

Mọi số liệu dẫn kèm đường dẫn tệp trong `results/`. Số đo dao động nhẹ giữa các lần chạy (tải Poisson + đồng hồ thật), nên các bảng dưới lấy từ đúng một lượt chạy đã lưu trong `results/`.

## Phần A: SLI, SLO và baseline

**A1.** SLI đã chọn:
- Latency: tỉ lệ request thành công có **TTFT ≤ 800 ms** (SLO: p95 TTFT ≤ 800 ms). Đo từ lúc gateway nhận request đến token đầu, nên hàng đợi, retry và backoff đều được tính.
- Availability: tỉ lệ request trả `200` (SLO 99% / 30 ngày). `good_rate` trong `results/*.json` là SLI gộp "thành công **và** TTFT trong ngưỡng".
- TTFT và TPOT tách riêng vì chúng phản ánh hai nút thắt khác nhau. TTFT bị chi phối bởi hàng đợi, prefill, retry. TPOT bị chi phối bởi tốc độ decode theo từng token. Gộp thành một "latency" thì một câu trả lời dài sẽ làm xấu số đo dù người dùng thấy chữ hiện ra ngay, và ngược lại một hàng đợi dài bị che bởi stream nhanh. Hai số cũng được tối ưu bằng hai hướng khác nhau (admission control/capacity cho TTFT, model/độ dài đầu ra cho TPOT). Baseline: TTFT p95 184,0 ms, TPOT p95 9,16 ms (`results/baseline.json`).

**A2.** Tự tính lại từ `results/baseline.requests.jsonl` (137 request, tất cả `status == 200`), sắp xếp rồi lấy phần tử `int(0.95·n)`: p95 TTFT = **184,0 ms**, p50 = 125,8 ms. Khớp hoàn toàn với `results/baseline.json` (`ttft_ms.p95 = 184.0`, `p50 = 125.8`), vì `lab.py` dùng đúng công thức nearest-rank này. Nếu dùng nội suy tuyến tính (numpy mặc định) số có thể lệch vài ms: đây là khác biệt phương pháp, không phải lỗi.

**A3.** SLO 99% trong 30 ngày: budget = 1% × 43 200 phút = **432 phút** (7,2 giờ) hoàn toàn lỗi. Ở 300 req/phút: 300 × 43 200 = 12 960 000 request, budget = **129 600 request lỗi**.

## Phần B: Resilience dưới chaos

**B1.** Bảng trước/sau theo từng hook (success / p95 TTFT ms / amplification). Mỗi dòng cộng dồn thay đổi của dòng trên; dòng cuối là `submission/policy.py` hiện tại. Dòng trung gian sinh bằng `lab.py chaos --policy <bản thử> --out results/ablation/<tên>`, trong đó tạm tắt bucket tenant và shedding để cô lập tác dụng của từng hook B.

| Thay đổi | errors | outage | ratelimit |
|---|---|---|---|
| starter (`results/before/chaos.json`) | 0,768 / 152,3 / 1,0 | 0,0 / – / 1,0 | 0,852 / 171,6 / 1,0 |
| + retry, full jitter, `retry-after` (`ablation/v1`) | 1,0 / 217,5 / 1,29 | 0,0 / – / 3,0 | 0,914 / 2095 / 1,31 |
| + circuit breaker (`ablation/v2`) | 1,0 / 216,4 / 1,29 | 0,0 / – / 0,26 | 0,926 / 2096 / 1,28 |
| + fallback `fallback-small` (`ablation/v3`) | 1,0 / 209,9 / 1,29 | 1,0 / 163,9 / 1,26 | 0,975 / 4049 / 1,62 |
| **final** + bucket + shedding (`results/chaos.json`) | **1,0 / 208,3 / 1,29** | **1,0 / 174,9 / 1,26** | **0,938 / 2165 / 1,49** |

Đọc bảng: retry cứu `errors` (0,768 → 1,0) nhưng một mình nó làm `outage` tệ hơn về tải (amplification 3,0: mỗi request đập 3 lần vào model đã chết). Breaker cắt amplification xuống 0,26 (phần lớn request bị từ chối ngay tại gateway) nhưng success vẫn 0 vì không có đường thay thế. Fallback mới đưa `outage` lên 1,0 với `fallback_share = 1.0`. Tất cả giữ amplification ≤ 1,6 ở `errors` và `outage`. Bucket/shedding ở dòng cuối không đổi các kịch bản này (shop 8 req/s thấp hơn `tenant_rate_per_s = 9`).

**B2.** Retry `429` (rate limit, tạm thời, có `retry-after`), `503` (quá tải/lỗi tạm), `504` (timeout) và `502` (stream rỗng): đều là lỗi tạm thời, lần sau có thể thành công. Không retry mọi 4xx còn lại như `400` (body sai) hay `401` (key sai): gửi lại y hệt sẽ lỗi y hệt, chỉ tốn một lượt gọi provider, tốn token rate limit và nhân tải vô ích, đúng lúc provider đang yếu. Có giới hạn: `max_attempts = 3` mỗi model, backoff mũ `base 50 ms`, trần 400 ms, full jitter `U(0, min(cap, base·2^n))` để các retry không đồng bộ thành đợt sóng (retry storm). Chạy `lab.py` cho thấy trung bình chỉ thêm 26–29% lượt gọi (amplification 1,26–1,29).

**B3.** Ở `ratelimit`, provider trả `retry-after ≥ 1 s`. Chờ đúng thời hạn đó cứu success (0,852 → 0,938 trong bản final) nhưng TTFT p95 vọt từ 171,6 ms lên **2165 ms**, tức vượt SLO 800 ms. Bản đối chứng bỏ qua `retry-after` (`results/ablation/nora/chaos.json`) giữ TTFT p95 238 ms nhưng success trở lại **0,852**: retry sớm chỉ nhận thêm 429 vì bucket của key chưa nạp lại. Vậy đánh đổi là: tôn trọng `retry-after` đổi TTFT lấy availability. Tôi chọn tôn trọng nó (cắt ở 2 s) vì với SLO 99% availability, một lỗi vĩnh viễn tệ hơn một request chậm, và retry sớm còn làm tăng tải đúng lúc bị giới hạn. Các request bị retry-after chậm nhưng vẫn trả lời được; số request vượt TTFT là phần `good_rate` (0,815) thấp hơn `success_rate` (0,938) trong `results/chaos.json`. Cách giảm đau thật sự không nằm ở retry mà ở token bucket phía gateway (Phần C) để không chạm trần ITPM ngay từ đầu.

## Phần C: Công bằng giữa tenant và load shedding

**C1.** Capacity `main-large`: 6 decode slot, thời gian phục vụ ≈ 0,12 s (TTFT) + 31 × 0,008 s (TPOT) ≈ 0,37 s, nên ≈ 6 / 0,37 ≈ **16 req/s** cho cả hệ thống (xem D2). Chọn `tenant_rate_per_s = 9`: lớn hơn tải hợp lệ của một tenant (shop ở 8 req/s trong `chaos`, ~9,3 req/s mỗi tenant ở bậc cao nhất của `ramp`) để không từ chối nhầm tải bình thường, nhưng nhỏ hơn capacity, nên một tenant ồn không thể một mình chiếm hết 16 req/s: nó bị chặn ở 9 req/s và phần còn lại (~7 req/s) vẫn dành cho tenant khác. `tenant_burst = 14` (≈ 1,5 giây tải) hấp thụ cụm đến Poisson mà không từ chối. Tổng rate của ba tenant (27) vượt capacity thực (16), nên cần thêm `max_inflight = 14` làm lớp thứ hai: số in-flight ≈ slot (6) + hàng đợi tối đa ≈ 8, tức chờ thêm tối đa ≈ 8/16 = 0,5 s, vẫn nằm trong 800 ms.

**C2.** Cùng tải `noisy` 30 req/s + `shop` 5 req/s:

| Bản | shop good_rate | shop p95 TTFT (ms) | noisy good_rate | noisy status |
|---|---|---|---|---|
| starter (`results/before/fairness.json`) | 0,111 | 9492 | 0,069 | 200: 276, 429: 28, 504: 1 |
| chỉ bucket (`results/ablation/bucketonly/fairness.json`) | 0,944 | 952 | 0,308 | 200: 103, 429: 202 |
| chỉ shedding (`results/ablation/shedonly/fairness.json`) | 0,500 | 452 | 0,459 | 200: 140, 503: 165 |
| **final** (`results/fairness.json`) | **0,944** | **384** | 0,328 | 200: 100, 503: 3, 429: 202 |

Ở bản starter hàng đợi chung của provider đầy request của `noisy`, `shop` chờ ~9,5 s ở p95 và 89% request của `shop` trượt SLO. Trả 503/429 ngay tốt hơn xếp hàng vì request chắc chắn trễ SLO nếu xếp hàng (thời gian chờ ≈ độ dài hàng đợi / 16 req/s) cũng chiếm slot và kết nối, làm trễ cả request đến sau (Little: hàng đợi dài → W lớn cho mọi người). Từ chối sớm tốn vài ms, giữ được các request còn lại trong SLO và để client quyết định retry/degrade. Bucket tách tenant (công bằng), shedding bảo vệ toàn hệ thống: chỉ riêng shedding (không tách tenant) thì `shop` bị từ chối lẫn với `noisy` (shop good_rate 0,5), chỉ riêng bucket thì p95 của shop vẫn lên 952 ms. Kết hợp mới cho p95 384 ms. Lưu ý `noisy` chỉ còn good_rate ≈ 0,33: đó là cái giá có chủ ý của việc cô lập.

**C3.** Token bucket trong bộ nhớ là cục bộ theo tiến trình. Với 3 replica gateway, mỗi replica có bucket riêng, nên một tenant thực sự được `3 × rate` (bị load balancer chia đều), tức giới hạn không còn đúng và tuỳ thuộc cách LB phân phối. Bản production cần trạng thái chung, thường là Redis với **script Lua** để chuỗi đọc–tính nạp–trừ token là nguyên tử (không race giữa các replica), dùng thời gian của Redis thay cho đồng hồ từng máy, và đặt TTL cho key. Ngoài ra nên giới hạn theo **token** (input + output ước lượng, TPM) thay vì theo request: một request prompt 20k token tốn gấp nhiều lần một request 100 token, và giới hạn của provider ở lab này chính là ITPM theo key. Cần thêm phương án khi Redis lỗi (fail open có cảnh báo, hoặc rơi về bucket cục bộ với `rate/N`).

## Phần D: Capacity, đầu gối, Little's law

**D1.** Đầu gối theo `first_step_below_slo_rps` (`good_rate < 0,99`): starter ở **20 req/s** (`results/before/ramp_meta.json`), bản final ở **16 req/s** (`results/ramp_meta.json`, do bản final chủ động từ chối một phần tải thay vì để trễ). Điều quan trọng là hình dạng sau đầu gối:

| offered (req/s) | goodput starter | p95 TTFT starter (ms) | goodput final | p95 TTFT final (ms) |
|---:|---:|---:|---:|---:|
| 4 | 3,50 | 152,6 | 3,50 | 152,1 |
| 8 | 6,33 | 180,8 | 6,33 | 199,6 |
| 12 | 11,83 | 373,5 | 11,83 | 380,5 |
| 16 | 17,50 | 593,8 | 17,17 | 573,9 |
| 20 | 9,17 | 1348,8 | 16,67 | 672,8 |
| 24 | 9,83 | 2787,1 | 16,50 | 716,5 |
| 28 | 3,17 | 4860,0 | 16,83 | 710,6 |

Starter: goodput **sụp** sau đầu gối (17,5 → 3,2 req/s) vì hàng đợi phình, p95 TTFT lên gần 5 s. Bản final: goodput giữ ổn định ≈ 16,5–17 req/s đến 28 req/s, và p95 TTFT dưới 800 ms ở mọi bậc. `max_goodput_rps` = 17,17 (`ramp_meta.json`), và goodput ở 28 req/s = 16,83, tức 98% mức tối đa (ngưỡng đề bài ≥ 80%).

**D2.** Little: L = λ·W. Thời gian phục vụ một request của `main-large` = TTFT 0,12 s + 31 × 0,008 s = 0,368 s (với `max_tokens = 32`). Với S = 6 slot, thông lượng tối đa lý thuyết λ_max = S / W = 6 / 0,368 ≈ **16,3 req/s**. Số đo `max_goodput_rps = 17,17` (cùng `ramp_meta.json`) cao hơn lý thuyết ~5%: sai khác nằm trong dao động đo (goodput lấy trên cửa sổ 6 s có phần request còn đang xử lý khi đóng cửa sổ, và TTFT sinh ngẫu nhiên 0,7–1,3×). Nghịch chiều: ở λ = 16 req/s, L = λ·W ≈ 5,9 request đang trong slot, đúng bằng 6 slot, nên đầu gối nằm ở khoảng 16 req/s và `max_inflight = 14` tương ứng 6 trong slot + 8 chờ.

**D3.** 60 req/s: 60 / 16,3 ≈ 3,7 nên cần tối thiểu **4** replica `main-large` ở 100% tải. Giả định chạy ở ≤ 70% tải để còn chỗ cho dao động Poisson và giữ p95 < 800 ms, nên cần 60 / (16,3 × 0,7) ≈ 5,3, làm tròn **6 replica** provider (36 slot), thêm 1 replica dự phòng (N+1) cho lỗi/rolling update: **7**. Gateway: tôi chưa đo riêng giới hạn của gateway (chạy thread Python stdlib), giả định mỗi replica gateway chịu được ~30 req/s như đã chạy ở bậc 28 req/s của `ramp` mà chưa thấy nghẽn, nên 60 req/s cần ≥ 2, và chọn **3 replica gateway** để có dự phòng. Giả định còn lại: kích thước prompt/đầu ra như lab (≈ 32 token ra), traffic Poisson, độ tương quan của chaos thấp, và bucket tenant dùng Redis chung (xem C3). Nếu dùng `fallback-small` (12 slot, ≈ 0,17 s/request, ≈ 69 req/s/replica) làm lớp tràn, số replica lớn có thể giảm nhưng chất lượng giảm.

## Phần E: Cảnh báo, runbook, postmortem

**E1.** Ngưỡng theo SRE Workbook, mỗi rule yêu cầu cả cửa sổ dài và ngắn (≈ 1/12) cùng vượt (`submission/alerts.json`). % budget tiêu trong cửa sổ dài = burn × (cửa sổ / 30 ngày):

| Rule | Mức | Cửa sổ dài / ngắn | Burn | % budget trong cửa sổ dài |
|---|---|---|---:|---:|
| `page-fast` | page | 60 / 5 phút | 14,4 | 14,4 × 1 h / 720 h = **2%** |
| `page-slow` | page | 360 / 30 phút | 6 | 6 × 6 h / 720 h = **5%** |
| `ticket-chronic` | ticket | 4320 / 360 phút | 1 | 1 × 72 h / 720 h = **10%** |

Kết quả `results/alerts.json`: `page-fast` bắt `fast_burn` sau **34 phút**, `page-slow` bắt `slow_burn` sau **273 phút**, `ticket-chronic` mở ticket cho `chronic` sau 2200 phút mà **không page** (`chronic_paged = false`), `blip` không bị page (`blip_paged = false`), và `noise_pages = 0` trên các spike ngắn. Cửa sổ ngắn chặn `blip` 3 phút (burn dài không đủ) và giúp cảnh báo tắt sớm khi đã hết sự cố. Bản starter (`results/before/alerts.json`, một rule 5 phút ở burn 1) page cả `blip` và `chronic` và có 5 page nhiễu.

**E2.** Runbook cho `page-fast` (burn ≥ 14,4 trong 1 h và 5 phút; ~2% budget/giờ, hết budget 30 ngày trong ~50 giờ nếu để yên):

1. **Triệu chứng.** Page "page-fast". Xác nhận bằng SLI: `success_rate`/`good_rate` giảm, TTFT p95 tăng.
2. **Đọc log JSON** (`*.requests.jsonl`): nhóm theo `status` và `reason` để phân loại: `provider_503`/`provider_504` (lỗi provider), `breaker_open` (breaker đã mở), `shed` (admission control từ chối), `tenant_rate_limit` (bucket), `provider_429` (rate limit provider). Xem `model`, `fallback`, `attempts` (retry nhiều?), `tenant` (một tenant chiếm tải?), `ttft_ms`/`tpot_ms`. Đối chiếu span `gen_ai.request.model`, `app.attempts`, `http.response.status_code`.
3. **Giảm thiểu theo thứ tự rẻ và an toàn trước:**
   a. Lỗi từ provider/model chính: xác nhận `fallback_model` đang bật (`fallback_share` > 0) và breaker mở cho model chết; nếu chưa, bật fallback `fallback-small`.
   b. Một tenant ồn (`tenant` chiếm phần lớn): siết `tenant_rate_per_s`/`tenant_burst` cho tenant đó.
   c. Quá tải toàn cục (nhiều `shed`, TTFT tăng): hạ `max_inflight` để giữ TTFT, tăng replica provider/gateway.
   d. Nếu 429 từ provider: kiểm tra ITPM, giảm retry (`max_attempts`), xin tăng quota.
   e. Tránh retry thêm khi amplification đã > 1,5: nó đang làm tệ hơn.
4. **Escalate** nếu sau 15 phút burn vẫn > 14,4, nếu `fallback_share` ≈ 1 mà vẫn lỗi, nếu lỗi nằm ở phía provider (mở ticket nhà cung cấp), hoặc khi đã tiêu > 5% budget; gọi SRE lead/owner của tenant bị ảnh hưởng.
5. **Đóng** khi burn cửa sổ 5 phút < 1 liên tục 30 phút và breaker đóng; khôi phục cấu hình đã nới/siết; ghi mốc thời gian, lập postmortem nếu tiêu > 2% budget.

**E3.** Postmortem không đổ lỗi, sự cố `fast_burn` (giả định; nguyên nhân dựng theo kịch bản mô phỏng):

- **Tóm tắt.** Một sự cố 60 phút ở phía provider làm 25% request lỗi (error ratio 0,25 trong `results/alerts.json`). Cảnh báo `page-fast` kích hoạt sau 34 phút kể từ lúc bắt đầu.
- **Tác động.** Tiêu **4,66%** error budget 30 ngày (`incidents.fast_burn.budget_consumed = 0.0466`), tương ứng 25% × 60 phút lỗi. Không vượt SLO tháng; `slow_burn` cũng tiêu 2,4% trong cùng tháng nên tổng budget đã dùng cho hai sự cố là ≈ 7%.
- **Timeline (phút so với lúc bắt đầu).** T+0: lỗi bắt đầu. T+34: `page-fast` page on-call (cả cửa sổ 60 và 5 phút vượt 14,4). T+35–45: xác định nhóm `reason` chủ yếu là `provider_503`, bật/xác nhận fallback và breaker. T+60: lỗi dừng. Đóng sau khi burn 5 phút < 1.
- **Nguyên nhân gốc (giả định).** Provider quá tải trong 1 giờ (503). Gateway không có cách phát hiện sớm hơn vì cửa sổ dài 60 phút cần thời gian tích luỹ để vượt 14,4; không có lỗi cấu hình phía ta, nhưng retry dày làm tăng tải lên provider đang yếu.
- **Điều làm tốt.** Cảnh báo bắt được sự cố mà không page nhầm (`noise_pages = 0`); retry có backoff + jitter, breaker và fallback đã có sẵn; log JSON có `reason`/`attempts`/`tenant` đủ để chẩn đoán; page đúng mức độ (không page `blip`, ticket cho `chronic`).
- **Điều cần cải thiện.** Thời gian phát hiện 34 phút vẫn dài: ngưỡng cửa sổ 60 phút phải đợi tích luỹ; chưa có dashboard hợp nhất theo `reason`; fallback chưa tự động ghi nhận chất lượng đầu ra thấp hơn; cần cảnh báo riêng cho tỉ lệ `fallback_share`.
- **Action items.** (1) Thêm rule page tốc độ cao hơn (burn 28,8 trong 15 phút/2 phút) để rút thời gian phát hiện. Chủ sở hữu: on-call SRE. (2) Dashboard TTFT/`reason`/`fallback_share` theo tenant. Chủ sở hữu: nhóm observability. (3) Diễn tập chaos định kỳ cho `outage`/`errors`. Chủ sở hữu: SRE lead. (4) Thảo luận SLA/quota với nhà cung cấp provider. Chủ sở hữu: nhóm platform.

## Ghi chú dùng AI

Tôi dùng Claude Code (Claude Sonnet 5.5) trong phiên làm việc này để đọc đề, viết `submission/policy.py`, `submission/alerts.json` và bản nháp báo cáo này, đồng thời chạy các lệnh `lab.py`. Cách kiểm tra lại: toàn bộ số trong báo cáo lấy từ các tệp `results/*.json`/`results/*.csv` do `lab.py` sinh (kể cả `results/before/` cho bản starter và `results/ablation/` cho các bản thử từng hook), tự tính lại p95 từ `baseline.requests.jsonl` (A2), tính tay lại các phép tính 432 phút, 129 600 request, % budget theo burn rate và Little's law, và chạy `python3 -m labkit`. Đây là kết quả của một lượt chạy đơn lẻ nên các số có dao động nhỏ giữa các lần chạy.
