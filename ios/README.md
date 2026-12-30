# Build แอปลง iPhone

ต้องมี: Mac ที่ลง Xcode 26, iPhone ที่ใช้ iOS 26 ขึ้นไป, บัญชี Apple Developer

**คน build ไม่มี iPhone:** ทำ "ครั้งแรก" ข้อ 1–3 แล้วข้ามไป [แจกผ่าน TestFlight](#แจกผ่าน-testflight)

มีสองแอป ขั้นตอน build เหมือนกัน เปลี่ยนแค่ชื่อโฟลเดอร์และ bundle ID (ตัวอย่างข้างล่างใช้ Speech Lab)

| แอป | โปรเจกต์ | bundle ID |
|---|---|---|
| **Jelly Mobile** (แอปจริง) | `ios/JellyMobile/JellyMobile.xcodeproj` | `com.jellymobile.app` |
| Speech Lab (แอปทดสอบ) | `ios/SpeechLab/SpeechLab.xcodeproj` | `com.jellymobile.speechlab` |

แต่ละแอปต้องมี `Config/Local.xcconfig` ของตัวเอง ต้องลงทะเบียน bundle ID และสร้างแอปใน App Store Connect แยกกัน

## ครั้งแรก

1. clone repo

   ```bash
   git clone https://github.com/dreamnaphat/jelly-mobile-ios.git
   ```

2. เปิด Xcode เข้า **Settings > Accounts** แล้วเข้าสู่ระบบด้วย Apple ID ของคุณเอง
3. ใส่ Team ID: คัดลอกไฟล์ตัวอย่าง แล้วแก้ `XXXXXXXXXX` เป็น Team ID ของคุณ (ไฟล์นี้ไม่ขึ้น git)

   ```bash
   cp jelly-mobile-ios/ios/SpeechLab/Config/Local.example.xcconfig jelly-mobile-ios/ios/SpeechLab/Config/Local.xcconfig
   ```

4. ต่อ iPhone ด้วยสาย กด "เชื่อถือ" แล้วเปิด **การตั้งค่า > ความเป็นส่วนตัวและความปลอดภัย > โหมดนักพัฒนา**
5. เปิด `ios/SpeechLab/SpeechLab.xcodeproj` เลือก iPhone ที่แถบด้านบน แล้วกด **Run** (⌘R)

## ครั้งต่อไป

`git pull` แล้วกด Run

## แจกผ่าน TestFlight

ไม่ต้องต่อ iPhone กับ Mac แต่ต้องใช้บัญชี Apple Developer แบบเสียเงิน และ Apple ID ใน Xcode ต้องมีสิทธิ์เซ็นและอัปโหลดในทีมนั้น
ชื่อเมนูอาจต่างไปเล็กน้อยตามรุ่นของ Xcode

### เตรียมครั้งเดียว (เจ้าของบัญชี)

1. **ลงทะเบียน iPhone หนึ่งเครื่อง** ที่ [Devices](https://developer.apple.com/account/resources/devices/list) กด + แล้วใส่ชื่อกับ UDID
   ใช้เครื่องของใครในทีมก็ได้ Apple ต้องมีอย่างน้อยหนึ่งเครื่องจึงจะสร้างไฟล์เซ็นสำหรับพัฒนาให้
   (ดู UDID: ต่อ iPhone กับคอม เปิด Finder หรือแอป Apple Devices / iTunes บน Windows แล้วกดข้อความใต้ชื่อเครื่องจนขึ้น UDID)
2. **ลงทะเบียน bundle ID** ที่ [Identifiers](https://developer.apple.com/account/resources/identifiers/list) กด + เลือก App IDs > App แบบ Explicit ใส่ `com.jellymobile.speechlab`
   ถ้าชื่อนี้ใช้ไม่ได้ ให้ตั้งชื่ออื่น แล้วใส่ชื่อเดียวกันที่ `APP_BUNDLE_ID` ใน `Local.xcconfig`
3. **สร้างแอป** ใน [App Store Connect](https://appstoreconnect.apple.com/apps) กด + > New App เลือก iOS และ bundle ID ข้อ 2 ชื่อแอปต้องไม่ซ้ำกับใครใน App Store ส่วน SKU ใส่ `speechlab`
4. **เพิ่มคนทดสอบ** เป็นผู้ใช้ใน App Store Connect > Users and Access แล้วเปิดแท็บ TestFlight ของแอป สร้างกลุ่ม Internal Testing และใส่ทุกคนในกลุ่ม (ไม่เกิน 100 คน)

### อัปโหลด (ทำบน Mac ทุกครั้งที่มีเวอร์ชันใหม่)

1. `git pull` แล้วเปิดโปรเจกต์ใน Xcode
2. แถบด้านบนเลือก **Any iOS Device (arm64)** ถ้าเลือก simulator อยู่ เมนู Archive จะกดไม่ได้
3. **Product > Archive** รอจนหน้าต่าง Organizer เปิด
4. กด **Distribute App** เลือก **TestFlight Internal Only** แล้วกด **Distribute**
5. รอ Apple ประมวลผล แล้วดูในแท็บ TestFlight ว่า build ขึ้นในกลุ่มแล้ว

ถ้าขึ้นว่าเลข build ซ้ำ ให้เปิด **Manage Version and Build Number** ตอนอัปโหลด

### คนทดสอบ

ลงแอป **TestFlight** จาก App Store เปิดคำเชิญในอีเมลบน iPhone แล้วกดติดตั้ง ไม่ต้องเปิดโหมดนักพัฒนา แต่ละ build ใช้ได้ 90 วัน

ทดสอบถอดเสียงแล้วส่งผลกลับ:

1. แท็บ "ถอดเสียงไทย" เลือกตัวถอดเสียง กดปุ่มค้าง รอจนปุ่มแดงแล้วอ่าน อ่านจบรอครึ่งวินาทีค่อยปล่อย
2. อ่านครบ 5 ประโยค เรียงอย่างไรก็ได้
3. กด **ส่งผลเป็นข้อความ** แล้วส่งทาง LINE หรือกด **คัดลอกผลทั้งหมด** ไปวาง ไม่ต้องแคปหน้าจอ

### ใช้ Jelly Mobile

**คน build:** ใส่ชื่อเซิร์ฟเวอร์ที่ได้จากผู้ดูแลใน `ios/JellyMobile/Config/Local.xcconfig` ครั้งเดียว ใส่แค่ชื่อ ไม่มี `https://` (ไฟล์นี้ไม่ขึ้น git)

```
SERVER_HOST = server.example.com
```

**คนใช้:** ใส่รหัสสมาชิกที่ได้จากผู้ดูแลครั้งเดียว ส่งรหัสให้กันเป็นการส่วนตัว ห้ามใส่ใน repo
ถ้าหน้าเข้าสู่ระบบมีช่อง "ที่อยู่เซิร์ฟเวอร์" แปลว่า build นั้นยังไม่ได้ใส่ `SERVER_HOST`

กดปุ่มค้าง รอจนปุ่มเปลี่ยนเป็นสีทึบค่อยพูด แล้วปล่อยเมื่อพูดจบ
ตรวจคำแปลบนจอก่อน กด "ส่ง" ถึงจะมีเสียง ถ้าไม่ถูกให้กด "พูดใหม่"

**B.2 สัมมนา:** แปลเสร็จแล้วพูดทันที ไม่มีขั้นตรวจ ต่อ audio interface ที่มี 2 ช่อง แล้วแอปจะเปลี่ยนไปฟังไมค์เอง ช่อง 1 พูดไทย ช่อง 2 พูดจีนกลาง ถ้าไม่ได้ต่อ ให้กดปุ่มค้างบนจอ
ปรับความไว เวลาเงียบ และสลับช่องได้ที่ปุ่มขวาบนของหน้า B.2

## ถ้าติดปัญหา

- **Archive แล้วขึ้นว่าทีมไม่มี device หรือสร้าง provisioning profile ไม่ได้:** ยังไม่ได้ลงทะเบียน iPhone (เตรียมครั้งเดียว ข้อ 1)
- **bundle ID ใช้ไม่ได้:** เปิดบรรทัด `APP_BUNDLE_ID` ใน `Local.xcconfig` แล้วตั้งชื่อที่ไม่ซ้ำ
- **build ไม่ผ่าน:** คัดลอกข้อความ error สีแดงทั้งหมดส่งกลับมาให้คนเขียนโค้ด
- **อย่าตั้ง Team ในหน้า Signing & Capabilities:** Xcode จะเขียนค่าลงไฟล์โปรเจกต์ แล้วชนกับโค้ดตอน pull
