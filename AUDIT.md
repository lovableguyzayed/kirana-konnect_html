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

Roz ka kaam - saaman jodna, bill banana, udhar likhna/lena, stock, kharcha, galla, bina internet bill - **sach me chalta hai**.
Lekin **saaman wapas (return) ke hisaab me asli galti hai**: kuch case me grahak ka udhar aur Home/Report ka paisa galat ho jata hai.
**Isliye jab tak H1 aur H2 thik hokar live na hon, return par bharosa na karein.** Baaki roz ka kaam use kiya ja sakta hai.
Live database me abhi 1 dukaan hai aur ek bhi return nahi hai, isliye kisi ka purana hisaab kharab nahi hua (sirf padh kar dekha, badla nahi).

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
| **Saaman wapas (return)** | Udhar, galla, Home, Report barabar rahein | **12 me se 9 case me number alag** | **Toota hua** | H1, H2 |
| Udhar likhna, paisa lena | Balance sahi | Waisa hi | Kaam karta hai | `shop_day.js` |
| Do grahak jodna/alag karna | Khata ek ho | Waisa hi (server test) | Kaam karta hai | pytest |
| Stock aaya (refill) | Stock badhe | Waisa hi, gram me bhi | Kaam karta hai | `shop_day.js` |
| Kam stock, expiry, offer, alert | Sahi list | Waisa hi | Kaam karta hai | tap test, pytest |
| Kharcha | Save, hataana | Waisa hi | Kaam karta hai | `shop_day.js` |
| Galla | Asli cash se milaan | Waisa hi | Kaam karta hai | `shop_day.js` |
| Wholesaler | Maal/payment likhna, galti sudharna | Likhna chalta hai, **galat entry hataane ka rasta nahi** | Adhura | M1 |
| Report (sale, munafa) | Galla/Home se mile | Return ke baad nahi milta | Adhura | H2 |
| Staff mode + PIN | Staff ko munafa/settings na dikhe | Waisa hi, server bhi rokta hai | Kaam karta hai | `shop_day.js`, `probe.py` |
| Dukaan alag-alag | Ek ka data doosre ko na dikhe | 11 koshish, sab ruki | Kaam karta hai | `probe.py` |
| Bina internet | Bill phone me rahe, baad me ek baar jaye | Waisa hi | Kaam karta hai | `shop_day.js` |
| Backup, CSV | File bane | Waisa hi (30,000 bill par bhi) | Kaam karta hai | speed test |
| Hindi / Hinglish | Poora app badle | Hindi me 10 screen dekhi; report PDF sirf English | Adhura | L3 |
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

## Progress

- [x] STEP 1 jaanch  - [x] STEP 2 report  - [ ] STEP 3 fix  - [ ] STEP 4 UI sample (manzoori ke liye ruke)  - [ ] STEP 5 dobara jaanch
