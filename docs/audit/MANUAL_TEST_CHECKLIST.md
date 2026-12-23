# Phone par test karne ki list

Yeh cheezein computer par test nahi ho sakti thi. Asli phone par ek-ek karke
tick karo. Pehle **sample data** ya ek test dukaan par karo.

## 1. Live karne se pehle (Render)
- [ ] `kirana-konnect-db` page par **expiry date** dekho. Free database 30 din baad band hota hai (DEPLOY.md).
- [ ] Purani app me Profile -> backup download karo aur file Google Drive par rakho.
- [ ] Render -> Environment: `SUPPORT_PHONE`, `SUPPORT_WHATSAPP`, `SUPPORT_EMAIL` bharo. Khali rahe to Help page par number nahi dikhega.
- [ ] Live hone ke baad `/healthz` kholo: `database: connected` dikhe aur `version` badla ho.
- [ ] Purana login chale; purane bill, stock aur udhar ka total pehle jaisa ho.

## 2. Roz ka kaam
- [ ] Home: aaj ki bikri dikhe. 5 bade tab: Home, Stock, Scan, Bill, Udhar.
- [ ] **Naya bill** -> saaman ka naam likho -> jodo -> Cash -> bill bane, stock kam ho.
- [ ] Khula saaman: "₹20 ka" likho -> wazan apne aap nikle.
- [ ] Aadha-aadha: 100 cash + 90 UPI + baaki udhar -> udhar me sirf baaki rakam jude.
- [ ] **Udhar likho**: bina bill ke, sirf naam aur rakam se (mobile number zaroori nahi).
- [ ] **Paisa mila** -> udhar kam ho; galat likha ho to entry daba kar hatao.
- [ ] Bill cancel -> stock wapas, udhar aur aaj ki bikri kam.
- [ ] Naya saaman -> **Taiyar list se chuno** -> 5 saaman dabao, daam likho -> sab Stock me dikhein.

## 2b. Bina internet (pehle ek baar internet ke saath Home kholo aur 10 second ruko)
- [ ] Airplane mode chalu -> app band karke phir kholo -> Home khule, upar "Internet nahi hai" ki patti dikhe.
- [ ] Cash bill, udhar bill, "Udhar likho" aur "Paisa mila" -> sab save ho, "sirf phone me" likha dikhe.
- [ ] Udhar list aur stock me yeh entry judi hui dikhein.
- [ ] Airplane mode band -> 15 second me patti hat jaye aur bill ko number mile. Har entry **ek hi baar** aayi ho.
- [ ] Jab tak patti me entry baaki ho: app delete ya uska data clear **mat** karo.

## 3. Phone ki cheezein
- [ ] Scan: camera ijazat maange, asli packet ka barcode padhe.
- [ ] Saaman ki photo: Stock -> saaman -> Photo jodo -> Camera (ijazat maange, photo khinche) aur Gallery, dono se. Photo Stock ki list, bill aur search me dikhe.
- [ ] Khula saaman bill me: Gram dabakar 250 likho -> jodo -> line par **Badlo** -> 750 karo -> daam sahi badle.
- [ ] Bill -> **Offer / Discount** -> ₹ ya % likho -> total kam ho aur receipt par discount dikhe.
- [ ] UPI QR: GPay / PhonePe / Paytm se scan karo -> rakam aur dukaan ka naam sahi ho, paisa aapke khaate me aaye.
- [ ] Bill -> WhatsApp: grahak ki chat khule.
- [ ] Phone ke akshar **sabse bade** karke Home, Bill aur Udhar dekho -> button na kate.
- [ ] Dhoop me screen padhi jaaye.

## 4. Android app (APK)
- [ ] Purani test app hatao, phir nayi `app-debug.apk` lagao (GitHub -> Actions -> kirana-konnect-test-apk).
- [ ] Nayi app, internet band -> "Internet nahi mila" aur "Phir koshish karo". (Dukaan ek baar khul chuki ho to seedha Home khule.)
- [ ] App ka logo (hara, safed dukaan aur "KC") phone ki screen par, app khulte waqt, Sign in par aur Home par dikhe.
- [ ] **Bluetooth printer**: printer chalu karo, phone ki setting -> Bluetooth me jodo (code 0000 ya 1234). App me Dukaan setting -> Bluetooth printer -> Printer chuno -> 58 ya 80 mm -> Test print karo. Hindi aur ₹ saaf chhape, daayi taraf kuch na kate.
- [ ] Bill -> Print -> seedha us printer par nikle. Printer band karke dabao -> saaf message aaye.
- [ ] Dukaan settings -> Backup -> Download -> file **Downloads** folder me mile.
- [ ] Bill -> WhatsApp -> "send with" khule aur **PDF** grahak ko jaaye.
- [ ] Printer na chuna ho: Bill -> Print -> "Bada printer (A4)" -> Android ka print screen khule.
- [ ] Back button pichhli screen par le jaaye.

## 5. Suraksha
- [ ] Dukaan settings -> **recovery code** banao aur kaagaz par likho.
- [ ] Password bhool gaye -> mobile + recovery code -> naya password chale.
- [ ] Staff mode chalu: munafa, hisab, settings band; bill bante rahein; PIN se khule.
- [ ] Backup -> Restore: **sirf test dukaan par** karke dekho.

## 6. OTP SMS (sirf MSG91 + DLT lene ke baad)
- [ ] `SMS_PROVIDER=msg91`, `MSG91_AUTHKEY`, `MSG91_OTP_TEMPLATE_ID` bharo; Jio, Airtel, Vi, BSNL par code 90 second me aaye.

## 7. Play Store se pehle
- [ ] Signing key banao aur 2 jagah sambhalo (mobile/MOBILE.md, part 4).
- [ ] `/privacy?lang=en` aur `/account-deletion` ke link Play Console me daalo; Data safety form bharo.
- [ ] Privacy aur Terms ek baar padho; jo aapke kaam par sahi na ho use badalwao.
- [ ] Naya personal developer account ho to 12 testers ke saath 14 din ka closed test.
