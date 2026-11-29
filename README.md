# زكي موشن 🎬 — دليل التثبيت الكامل

مولد فيديوهات AI حقيقية، مجاني ١٠٠٪. شغال بطريقتين:

| الوضع | لمن | السرعة | الطول |
|---|---|---|---|
| ☁️ سحابي | أي جهاز، حتى ضعيف أو موبايل | ثوانٍ | لحد 8.5 ثانية |
| 🖥️ محلي | جهاز فيه كرت NVIDIA (6GB+) | دقائق | 10 ثواني كاملة @ 24fps |

السحابي يشتغل فوراً بدون أي تثبيت (افتح index.html أو الموقع). المحلي يحتاج التجهيز مرة وحدة تحت.

---

## ☁️ الوضع السحابي (صفر تثبيت)

1. افتح التطبيق وخليه على "تلقائي" أو "سحابي".
2. اكتب الوصف واضغط "ولّد الفيديو". جاهز.
3. فيه حصة يومية مجانية. إذا خلصت: سجّل حساب مجاني على huggingface.co، اعمل Access Token (من Settings → Access Tokens، نوع Read)، وحطه بخانة "الإعدادات المتقدمة" بالتطبيق — بترتفع حصتك.

## 🖥️ الوضع المحلي (مرة وحدة ~12GB تحميل)

### 1) نزّل ComfyUI (النسخة المحمولة)
- من: https://github.com/comfyanonymous/ComfyUI/releases
- حمّل ملف `ComfyUI_windows_portable_nvidia...7z` وفك ضغطه (برنامج 7-Zip).

### 2) ثبّت إضافة GGUF
- من: https://github.com/city96/ComfyUI-GGUF
- اضغط Code → Download ZIP، فك الضغط، وحط المجلد داخل:
  `ComfyUI_windows_portable\ComfyUI\custom_nodes\ComfyUI-GGUF`
- شغّل ComfyUI مرة (ملف `run_nvidia_gpu.bat`) حتى يثبّت متطلباته، وسكّره.

### 3) نزّل 3 ملفات موديل (~12GB مجموعاً)

| الملف | الرابط | حطه بـ |
|---|---|---|
| الموديل الرئيسي Q4 (3.4GB) | https://huggingface.co/QuantStack/Wan2.2-TI2V-5B-GGUF/resolve/main/Wan2.2-TI2V-5B-Q4_K_M.gguf | `ComfyUI\models\unet` |
| مشفر النص (6.7GB) | https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors | `ComfyUI\models\text_encoders` |
| الـ VAE (1.4GB) | https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors | `ComfyUI\models\vae` |

كرت 6-7GB VRAM؟ نزّل نسخة Q3 الأصغر بدل Q4:
https://huggingface.co/QuantStack/Wan2.2-TI2V-5B-GGUF/resolve/main/Wan2.2-TI2V-5B-Q3_K_M.gguf
(والتطبيق بيلقطها تلقائياً)

### 4) التشغيل كل مرة
1. شغّل `run_nvidia_gpu.bat` (ComfyUI) واستنى لما يفتح.
2. شغّل `START.bat` من مجلد زكي موشن — بيفتح المتصفح على التطبيق.
3. اكتب وصفك واستمتع 🎬

---

## ملاحظات مهمة

- **الوقت:** محلياً مقطع الـ 10 ثواني ياخد ~10-20 دقيقة على RTX 3060 Ti (جودة 720p)، وأقل على 480p. هاد طبيعي.
- **الرام 16GB:** سكّر كروم والبرامج التقيلة قبل التوليد، خصوصاً على 720p.
- **الحرارة:** الكرت بيشتغل 100% وصوت المراوح بيعلى — طبيعي وآمن.
- **الخصوصية:** الوضع المحلي كله على جهازك، شغال أوفلاين بعد التحميل. السحابي يروح وصفك لخوادم Hugging Face.
- إذا علق شي، ابعت سكرينشوت من التطبيق ومن نافذة ComfyUI السوداء.
