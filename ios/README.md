# Build แอปลง iPhone

ต้องมี: Mac ที่ลง Xcode 26, iPhone ที่ใช้ iOS 26 ขึ้นไป, บัญชี Apple Developer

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

## ถ้าติดปัญหา

- **bundle ID ใช้ไม่ได้:** เปิดบรรทัด `APP_BUNDLE_ID` ใน `Local.xcconfig` แล้วตั้งชื่อที่ไม่ซ้ำ
- **build ไม่ผ่าน:** คัดลอกข้อความ error สีแดงทั้งหมดส่งกลับมาให้คนเขียนโค้ด
- **อย่าตั้ง Team ในหน้า Signing & Capabilities:** Xcode จะเขียนค่าลงไฟล์โปรเจกต์ แล้วชนกับโค้ดตอน pull
