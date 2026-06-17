# Invoice Processors - Quick Start Guide

## View the Landing Page

### Option 1: Open Directly (Easiest)
Simply double-click on `index.html` in your file browser, or run:
```bash
# Windows
start index.html

# Or just drag index.html into your web browser
```

### Option 2: Local Server (Recommended)
Using a local server ensures all features work correctly:

**Windows:**
```bash
# Double-click start.bat
# OR run in terminal:
python -m http.server 8080
```

Then open: http://localhost:8080

**macOS/Linux:**
```bash
cd landingpage
python3 -m http.server 8080
```

Then open: http://localhost:8080

## Test Language Switching

1. Open the landing page
2. Look for the language selector in the top-right corner (🇬🇧 English / 🇪🇸 Español)
3. Click to switch between English and Spanish
4. Your preference is saved automatically

## Test Mobile View

### In Browser:
1. Open the landing page
2. Press F12 to open Developer Tools
3. Click the device toggle icon (or Ctrl+Shift+M)
4. Select a mobile device from the dropdown

### On Actual Device:
1. Start local server (see Option 2 above)
2. Find your computer's IP address:
   - Windows: `ipconfig` (look for IPv4)
   - macOS/Linux: `ifconfig` or `ip addr`
3. On your mobile device, open: `http://YOUR_IP:8080`

## Customization

### Change Colors:
Edit [assets/css/main.css](assets/css/main.css) - look for `:root` variables at the top

### Change Text:
Edit [assets/js/i18n.js](assets/js/i18n.js) - update the `translations` object

### Add Images:
1. Place images in `assets/images/`
2. Reference them in `index.html`

## Integration with Main App

### Add to Flask app:
```python
# In your main app.py or blueprints
from flask import send_from_directory

@app.route('/')
def landing():
    return send_from_directory('landingpage', 'index.html')

@app.route('/landing/<path:filename>')
def landing_assets(filename):
    return send_from_directory('landingpage', filename)
```

### Separate Deployment:
- Deploy to Netlify, Vercel, or GitHub Pages
- Point your main domain to the landing page
- Keep the app at app.yourdomain.com or yourdomain.com/app

## Need Help?

Check the full [README.md](README.md) for detailed documentation.

## Next Steps

1. ✅ View the landing page
2. ✅ Test language switching
3. ✅ Test responsive design
4. 📝 Customize colors and branding
5. 🖼️ Add real screenshots and images
6. 🚀 Deploy to production

Enjoy your new landing page! 🎉
