# AUDIT - Kirana Konnect (31 December 2026)

Purani report (July 2026) git history me hai. Yeh report nayi jaanch par bani hai.
**Nayi chat me kaam yahan se shuru karein: sabse neeche "Progress" dekhein.**

## App ke baare me maine kya samjha (jagah khali thi, code se samjha)

| Sawal | Kya samjha |
|---|---|
| Naam | Kirana Konnect |
| Kaam | Kirana dukaan ka roz ka kaam: bill, udhar, stock, galla/kharcha, wholesaler, report |
| Kaun chalata hai | Dukaandar, aur staff (staff mode me kam permission). Grahak ko sirf bill/reminder milta hai |
| Bana kisme hai | Flask + PostgreSQL (Neon), Render par; HTML/JS screens; Android APK (Cordova) |
| Bhasha | English, Hinglish, Hindi |

## Faisla

Roz ka kaam - saaman jodna, bill banana, udhar likhna/lena, stock, kharcha, galla, bina internet bill, saaman wapas - **test dukaan par sach me chalta hai**.
Return ke hisaab ki asli galti (H1, H2) thik hai aur 31 Dec 2026 se live hai.
Asli phone par scanner, printer, notification aur APK test nahi hue, isliye unki guarantee nahi hai.
Live database me jaanch ke samay 1 dukaan thi aur ek bhi return nahi tha, isliye kisi ka hisaab kharab nahi hua (sirf padha, badla nahi).

## Feature table

"Kaam karta hai" = maine test dukaan par chala kar dekha.

| Feature | Kya hona chahiye | Abhi kya hota hai | Status | Saboot |
|---|---|---|---|---|
| Naya account, sign in, sign out | Khule, galat par saaf message, sign out ke baad kuch na dikhe | Waisa hi | Kaam karta hai | `shop_day.js` |
| Password bhool gaye (recovery code) | Code se naya password | Waisa hi (server test) | Kaam karta hai | pytest |
| SMS OTP | SMS aaye | Key nahi lagi, band hai | Test nahi ho paya | MSG91 key chahiye |
| Saaman jodna (ginti, kg, litre) | Save ho, stock bane | Waisa hi | Kaam karta hai | `shop_day.js` |
| Bill: cash, udhar | Bill bane, stock ghate | Waisa hi, double tap par ek hi bill | Kaam karta hai | `shop_day.js` |
| Bill: UPI, cash + UPI, GST, discount, round off | Hisaab sahi | Waisa hi | Kaam karta hai | random test, 134 bill |
| Bill PDF | Khule | Waisa hi | Kaam karta hai | `shop_day.js` |
| Bill cancel | Stock aur paisa wapas | Waisa hi | Kaam karta hai | `shop_day.js` |
| Galat bill sudharna | Purana cancel, naya bane | Screen khulti hai; poora flow server test se | Kaam karta hai | pytest, `shop_day.js` |
| Saaman wapas (return) | Udhar, galla, Home, Report barabar rahein | Pehle 12 me se 9 case galat the; fix ke baad sab sahi | Kaam karta hai | 14 naye test, random test 122 bill |
| Udhar likhna, paisa lena | Balance sahi | Waisa hi | Kaam karta hai | `shop_day.js` |
| Do grahak jodna/alag karna | Khata ek ho | Waisa hi (server test) | Kaam karta hai | pytest |
| Stock aaya (refill) | Stock badhe | Waisa hi, gram me bhi | Kaam karta hai | `shop_day.js` |
| Kam stock, expiry, offer, alert | Sahi list | Waisa hi | Kaam karta hai | tap test, pytest |
| Kharcha | Save, hataana | Waisa hi | Kaam karta hai | `shop_day.js` |
| Galla | Asli cash se milaan | Waisa hi | Kaam karta hai | `shop_day.js` |
| Wholesaler | Maal/payment likhna, galti sudharna | Likhna chalta hai; galat entry ke saamne hatane ka button hai, pehle poochta hai | Kaam karta hai | `shop_day.js`, pytest |
| Report (sale, munafa) | Galla/Home se mile | Fix ke baad milta hai | Kaam karta hai | random test |
| Staff mode + PIN | Staff ko munafa/settings na dikhe | Waisa hi, server bhi rokta hai | Kaam karta hai | `shop_day.js`, `probe.py` |
| Dukaan alag-alag | Ek ka data doosre ko na dikhe | 11 koshish, sab ruki | Kaam karta hai | `probe.py` |
| Bina internet | Bill phone me rahe, baad me ek baar jaye | Waisa hi | Kaam karta hai | `shop_day.js` |
| Backup, CSV | File bane | Waisa hi (30,000 bill par bhi) | Kaam karta hai | speed test |
| Hindi / Hinglish | Poora app badle | Teeno bhasha me screens dekhi; report PDF bhi ab teeno me | Kaam karta hai | screenshots |
| Camera scanner, Bluetooth printer, phone notification, WhatsApp bhejna, APK | Asli phone par chale | - | Test nahi ho paya | Yahan asli phone nahi hai |
| Contact/Support | Number dikhe | "being set up" likha hai | Adhura | Render par number bharna hai |

## Kamiyon ki list

| # | Kahan | Asli vajah | User par asar | Type | Priority |
|---|---|---|---|---|---|
| H1 | Receipt > saaman wapas (`app.py` return_bill_items) | Udhar chuka dene ke baad return par cash lautate hain, par us bill ka udhar aur jama paisa kam nahi hota | Rs 200 cash lauta diya, phir bhi grahak ka Rs 200 advance dikhta hai: **dukaan ka nuksaan**. Galla me sale minus me | Logic | High |
| H2 | Home (`get_dashboard_stats`), Report (`api_sales_data`) | Lautaya hua paisa Home me ghatta nahi; poora return hua bill Report me ulta minus hota hai | Rs 200 bill, Rs 100 return: sale Rs 100 par Cash Rs 200 | Logic | High |
| M1 | Khata > Wholesaler | Entry hataane ka API aur button dono nahi | Galat Rs 50,000 likh diya to hat nahi sakta | Functionality | Medium |
| M2 | Naya account (`form_signup`, `auth_signup`) | Number ka 6-9 check, naam ki lambai, khali-space password check nahi | 0000000000 se account; lamba naam par "server error" | Backend | Medium |
| M3 | Bill save (`save_bill`) | Wazan ki upar ki seema nahi, daam x ginti ka milaan nahi | App se nahi hota; seedhe API se galat bill ban sakta hai | Backend | Medium |
| M4 | Kai API | Galat type ka data check nahi hota | Saaf message ki jagah "Internal server error" | Backend | Medium |
| M5 | `docs/audit/tools/e2e_shop_day.js` | Purani screens ke liye likha tha | Poore din ka test chal hi nahi raha tha | Test | Medium |
| L1 | Taareekh (`_parse_date`) | Saal 0001 / 9999 bhi maan leta hai | Expiry "01/01/1" | Backend | Low |
| L2 | Low stock screen | Ginti ka shabd | "1 items" | UI | Low |
| L3 | Report PDF | Sirf English | Hindi user ko dikkat | Functionality | Low |
| L4 | `app.py` aakhri line | debug mode on | Seedhe chalane par khatra (Render gunicorn se chalata hai, wahan asar nahi) | Backend | Low |
| L5 | `errors.js` | Browser ka harmless animation error bhi darj | Error list me kachra | Backend | Low |
| L6 | Staff discount limit | Bina internet bana bill roka nahi jata (sale ho chuki hoti hai) | Staff limit se zyada de sakta hai, par malik ko alert aata hai | Logic | Low |

Button: 26 screens par 446 tap, 0 kharab. Rang ka contrast: 16 screens, sab theek. 320/360/820 px par koi text nahi kata.
Speed (3,000 saaman, 30,000 bill): har screen ka data 0.25 second ke andar; sirf bills ki poori CSV 3.5 second.

## Kya thik hua (live)

| # | Haal |
|---|---|
| H1, H2 | Thik. `tests/test_returns_and_input.py` |
| M1 | Server API bana (`DELETE /api/suppliers/<id>/entries/<id>`); button bhi ban gaya (Khata > Thok wale > naam) |
| M2, M3, M4 | Thik, test ke saath |
| M5 | Purana test hata kar `docs/audit/tools/shop_day.js` banaya |
| L1, L2, L3, L4, L5 | Thik |
| L6 | Jaan-boojh kar waisa hi: bina internet hui sale roki nahi ja sakti, malik ko alert milta hai |
| Extra | Chuka hua udhar lautate samay ab "Cash / UPI" chunne ka button aata hai (pehle hamesha cash maan leta tha) |

## Zaroori nahi, par achhe idea (banaye nahi)

- Grahak ko mahine ka udhar hisaab PDF me bhejna
- Do dukaan ek hi login se

## Naya design (manzoor sample ke 27 sudhaar, live)

Sample: `docs/audit/ui-sample/poori-app.html`. Sample aur asli app saath-saath: `docs/audit/ui-sample/milaan-1.png`, `-2`, `-3`.

| Screen | Kya bana |
|---|---|
| Home | 8 kaam seedhe upar, udhar / khatam / expiry ek patti me, munafa-kharcha ek line, pichhle bill me saaman ka naam |
| Naya bill | Ek saaman ek line, 1 bachne par "-" ki jagah hatao (jaldi me do baar dabne par nahi hatta), GST/chhoot nazar me |
| Purane bill | Saaman ke naam se pehchaan aur khoj, taareekh, Cash, UPI, poore filter ka total |
| Udhar | 30 din se purana udhar alag, list se hi WhatsApp reminder |
| Stock | Stock ki kharid keemat (sirf malik ko), Maal aaya / Naya / Taiyar list |
| Naya saaman | Zaroori cheezein ek screen par, Save hamesha nazar me (keyboard khula ho tab bhi) |
| Maal aaya | Kisse aaya + cash/UPI/udhar: stock aur thok wale ka khata ek saath save, ya dono nahi; bina internet bhi |
| Kharcha | Chhota form, neeche aaj ki list |
| Galla | Kitna hona chahiye sabse upar, likhte hi kam/zyada |
| Hisab | Pichhle din/hafte/mahine se tulna, apni taareekh |
| Thok wale | Har entry par hatane ka button |

Database me koi badlav (naya column/table) nahi. Sample se ek jaan-boojhkar fark: aaj ki tulna **kal ke isi waqt tak** ki bikri se hai,
warna subah har din "kam" dikhta.

## Launch se pehle ke kaam (1 Jan 2027 ki jaanch, user ka PART 1 / PART 2 prompt)

Faisla: **SUDHAR KE LAUNCH KARO**. User ne "Sab P0" kaha. Niyam: ek baar me ek step, pehle files batao, har step ke baad phone par test ka tareeka,
user ki OK ke baad hi agla step. Live karna, server/database badalna, paisa lagana: har baar alag se poochna. Number user ko dikhi report wale hain.

| No. | Kami | Saboot | Priority | Haal |
|---|---|---|---|---|
| 1 | Server America (Oregon) me, database Singapore me | Ek cash bill = 19 sawal database se; 180 ms door rakh kar naapa: bill 4.2 s, udhar 5.7 s, paisa mila 4.7 s (paas ho to 0.2 s) | P0 | **taiyar, rehearsal 31/31; asli badlav user ke time par.** Database server ke paas America me (pata aur APK wahi, free); naap: abhi bill 4.3 s / udhar 5.0 s -> 0.3 / 1.0 s. Doosra raasta, server Singapore me (naya pata, nayi APK): 0.2 / 0.4 s |
| 2 | Free server so jata hai | Render log, 7 start: server taiyar hone me 81-105 s; memory ki had 512 MB | P0 | user ki haan baaki ($7/mahina) |
| 3 | Password bhoole to dukaan band | Code ki yaad Home par sabse neeche thi | P0 | **live, 1 Jan 2027** (asli phone par user dekhega) |
| 4 | Madad page par koi number nahi | live `/contact`; Render me SUPPORT_* khali | P0 | user se naam, phone, WhatsApp, email baaki |
| 5 | Copy ka purana udhar "Udhar likho" se aaj ki bikri me judta tha | 5,719 -> 8,119 | P0 | **live, 1 Jan 2027** (asli phone par user dekhega) |
| 6 | Asli phone par jaanch nahi | scan, photo, print, WhatsApp, 9 baje ka message (CMF Phone 1) | P0 | user ke phone par |
| 7 | 1,50,000 ka udhar bina sawal save | `static/js/udhar.js` | P1 | baaki |
| 8 | Taiyar list kharid daam nahi maangti, munafa 0 | `templates/ready_items.html` | P1 | baaki |
| 9 | Home par 22 button, munafa sabko dikhta hai | `templates/dashboard.html` | P1 | baaki |
| 10 | Mushkil shabd (Hisab, Khabar, Taiyar list, ...) | | P1 | baaki |
| 11 | Server jawab na de to bhi "Internet nahi hai" | `templates/receipt.html:24` | P1 | baaki |
| 12 | 40,000 bill ka backup 429 MB memory | `/export/backup.json`, roz ki copy bhi | P1 | baaki |
| 13 | Mobile number ki pushti nahi | sign-up, OTP band | P1 | baaki (SMS paid) |
| 14 | Galat password / nayi dukaan ki had pate (IP) par; Render par sabka pata ek ho sakta hai (andaza) | `request.remote_addr` | P1 | baaki, pehle live par dekhna |
| 15 | Neon free: 100 CU-ghante/mahina = sabse chhoti size par 400 ghante (andaza) | | P1 | baaki |
| 16 | Aadha likha naya saaman app band hone par gayab | `/add-item` | P1 | baaki |
| 17 | Play Store: naye personal account ko 12 tester, 14 din | | P1 | user |
| 18 | UDYAM number bill par nahi (23 Dec ki redesign me hata; column abhi hai) | | P2 | baaki |
| 19 | Chini/Namak par mirchi icon; search ka "x" barcode par | | P2 | baaki |
| 20 | Server error par Taiyar list aur Setting chup | | P2 | baaki |
| 21 | `/healthz` error ki jagah sabko dikhata hai | | P2 | baaki |

**Step 1 (number 3 aur 5), kya bana:**
- Home par password code ki yaad sabse upar. Tabhi jati hai jab "Maine likh liya" dabe; X ya Back se band karo to phir poochhti hai (`kk_code`, sirf is phone par). Setting me banaye code par bhi wahi niyam. Staff wale phone par nahi dikhti.
- "Udhar likho" me jis grahak ka pehle koi udhar nahi: sawal "Yeh udhar kab ka hai?" -> "Aaj saaman liya" / "Copy ka purana udhar". Purane grahak par koi sawal nahi. Bina internet bhi.
- Database me koi badlav nahi.

## Aapko kya karna hai

- Step 1 apne phone par dekhna (password code ki patti, copy ka purana udhar)
- Database badalne ka time batana; us waqt Neon se ek line copy karke Render me paste karni hai (password chat me na aaye, isliye aap)
- Paid server ($7/mahina) par haan ya na
- Madad page ke liye naam, phone, WhatsApp, email (Render me SUPPORT_NAME, SUPPORT_PHONE, SUPPORT_WHATSAPP, SUPPORT_EMAIL)
- Asli phone par scanner, printer, notification dekhna; SMS OTP chahiye to MSG91 key

## Progress

- [x] STEP 1 jaanch
- [x] STEP 2 report
- [x] STEP 3 backend/logic fix
- [x] STEP 4 UI sample bana. User ne "IMPLEMENT KARO" kaha.
  Tulna: `docs/audit/ui-sample/tulna.html` (abhi wali, A, B, C ek hi data ke saath). Meri salah ab **Design C** (purana concept + sudhaar), kyunki A aur B me kuch purani cheezein chhoot rahi thi. User ne abhi chuna nahi.
  **Naya base (user ne kaha: aaj wala design hi rakho, sirf kamiyan sudharo):** `docs/audit/ui-sample/amne-samne.html`, 12 sudhaar (Home 4, Bill 4, Udhar 3, Thok wale 1), asli screen par sirf dikhane ke liye lagaye. Design A, B, C ab sirf reference. App ka code nahi badla; "IMPLEMENT KARO" ka intezaar.
  **Sabse naya sample (user: pehla sample adhura tha):** `docs/audit/ui-sample/poori-app.html` / `.pdf`, 11 screens, 27 sudhaar, aaj wale design par. Naya kaam jisme backend bhi lagega: Maal aaya me thok wale ka udhar, purane bill me taareekh/Cash/UPI/saaman se khoj, Hisab me taareekh aur kal se tulna, Home par expiry. Database badlav ki zaroorat nahi dikhti. Abhi app me kuch nahi bana; "IMPLEMENT KARO" ka intezaar.
- [ ] STEP 5 aakhri jaanch: backend ki ho chuki (Critical/High baaki nahi); UI lagne ke baad phir karni hai
- [x] STEP 4: poori-app ke 27 sudhaar asli app me bane (APP_VERSION `2026-12-31-design`).
- [x] STEP 5 dobara jaanch: SQLite par 262 pass (7 sirf PostgreSQL ke liye), PostgreSQL par 269 pass (khali database par), `shop_day.js` 29/29, tap test 29 screens / 505 button / 0 dikkat, 360px Hinglish aur 320px teeno bhasha me kuch bahar nahi nikla, offline aur staff mode dekha. Koi Critical/High baaki nahi mila. Asli phone par nahi dekha.
- [x] LIVE: 31 Dec 2026, user ki haan ke baad (`main` = fc387dc, version `2026-12-31-design`). Return fix (H1, H2) bhi live.
- [x] APK 20042 (purani key) user ko seedhe di, public release nahi. Notification test 9/9 pass build 20043 par; `mobile/alerts-test.sh` me test-phone ke launcher ka dabba hataya.
- [ ] Baaki, user ke phone par: scanner, photo, print, WhatsApp, notification (phone: CMF Phone 1). Render me SUPPORT_* bharna.
- [x] P0 Step 1 (number 3 aur 5) bana, 1 Jan 2027, version `2027-01-01-password-udhar`. SQLite 262 pass (7 sirf PostgreSQL ke liye), PostgreSQL 269 pass, `shop_day.js` 31/31 (2 naye), password ki poori kahani 15/15, copy ka udhar 13/13 (bina internet bhi), tap test 29 screens / 471 button / 0 dikkat, 320 px teeno bhasha, staff mode. Asli phone par test nahi hua. User ki haan par 1 Jan 2027 ko live (`e1b124c`): Render deploy theek, `/healthz` database connected, live ki `udhar.js`/`lang.js` wahi jo test hui, sign-in page bina galti, galtiyon ki list me kuch naya nahi.
- [ ] P0 Step 2, number 1 (database ko server ke paas lana). **Code aur rehearsal taiyar, kuch live nahi, asli data copy nahi hua.**
  - Naya khaali free Neon project `kirana-konnect-america` (`muddy-recipe-48451791`, aws-us-west-2 = Oregon, PostgreSQL 18, 0.25-2 CU, purane jaisa). **Usme test data kabhi na daalein**: khaali na ho to copy nahi hoti.
  - `app.py`: jab `OLD_DATABASE_URL` = `DATABASE_URL`, server kuch nahi likhta (503), sirf padhna aur sign in chalta hai. Phone bill/udhar/paisa/kharcha/maal apni line me rakhta hai. `/healthz` par `moving`. Iske bina copy ke 1-2 minute ka bill purane database me reh jata.
  - `docs/audit/tools/move_day.js`: poora badlav 2 dukaan, 2 phone ke saath, 2 baar 31/31: kuch chhoota nahi, kuch do baar nahi, sign in wahi, galat pata par purana server chalta raha, restart par dobara copy nahi.
  - Asli doori (180 ms) par copy: 11 MB, 880 bill = 60 s, 84 MB memory. Beech me rokne par naye database me 0 row.
  - Live aur naye database ki banawat ek jaisi (21 table, column aur index ka md5 wahi). Live me 1 dukaan, 51 bill, 12 grahak, 129 saaman.
  - SQLite 269 pass (7 sirf PostgreSQL ke liye), PostgreSQL 276 pass, `shop_day.js` 31/31. Asli Render + Neon par: test nahi hua.
  - Tareeka: `DEPLOY.md` "Moving to another database". Render: pehle `OLD_DATABASE_URL` (abhi wala pata) + ye code live, 3 minute ruko, phir `DATABASE_URL` me naya pata + deploy, phir jaanch, phir `OLD_DATABASE_URL` hatao.
  - User ki haan mil gayi ("Haan, abhi karo", 1 Jan 2027). **Ruka hai:** user ko Neon ka naya pata Render me `NEW_DATABASE_URL` naam se daalna hai (password chat me nahi aana chahiye). Uske baad isi kram me, Render API se, koi value print kiye bina:
    1. `NEW_DATABASE_URL` ki jagah jaancho (`ep-tiny-resonance-bfeaeq11`, us-west-2, `neondb`), naya database khaali ho. 2. `DATABASE_URL` ki value `OLD_DATABASE_URL` me. 3. Work branch ko `main` par (deploy 1), `/healthz` par `moving` dikhe. 4. 3 minute ruko, purane database ki ginti lo.
    5. `NEW_DATABASE_URL` ki value `DATABASE_URL` me, deploy 2. 6. `/healthz` par `moving` nahi, 129 saaman; dono database ki ginti milao. 7. `OLD_DATABASE_URL` aur `NEW_DATABASE_URL` hatao.
    **Jab tak `OLD_DATABASE_URL` = `DATABASE_URL` hai, naya code live karne par app likhna band rakhegi.** Abhi `OLD_DATABASE_URL` Render me nahi hai (jaan-boojh kar hataya).
  - Dhyan: roz ki copy (`kirana-backup`) bhi Oregon me hai. Purana Singapore wala project kuch hafte rakhna.
- [ ] P0 Step 2b: number 2 (paid server), user ki haan ke baad
- [ ] P0 Step 3: number 4 (madad ka number), user ke number ke baad; phir number 6 user ke phone par
