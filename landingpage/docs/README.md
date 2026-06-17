# Invoice Processors - Landing Page

A modern, responsive single-page landing website for Invoice Processors, built with clean HTML, CSS, and JavaScript.

## Features

### Design
- ✨ Modern, clean design with smooth animations
- 📱 Fully responsive (mobile, tablet, desktop)
- 🎨 Professional blue/white color palette with green accents
- 🔄 Smooth scrolling navigation
- 💫 Scroll-triggered animations using AOS library

### Sections
1. **Hero Section** - Compelling headline with trust indicators
2. **How It Works** - 3-step process visualization
3. **Features** - 9 key features with icons and descriptions
4. **Pricing** - 6 pricing tiers with detailed comparison
5. **Security & Compliance** - Security features and certifications
6. **FAQ** - Accordion-style frequently asked questions
7. **Final CTA** - Call-to-action with contact information
8. **Footer** - Links and company information

### Functionality
- 🌐 **Multi-language Support** (English/Spanish)
  - Language preference saved to localStorage
  - Automatic browser language detection
  - Smooth language switching without page reload
- 📱 **Mobile Menu** - Hamburger menu for mobile devices
- 🎯 **Smooth Scroll** - Animated scrolling to sections
- ❓ **FAQ Accordion** - Expandable/collapsible FAQ items
- 🎨 **Navbar Effects** - Sticky navbar with scroll effects
- ♿ **Accessibility** - Semantic HTML and ARIA labels

## File Structure

```
landingpage/
├── index.html                 # Main HTML file
├── assets/
│   ├── css/
│   │   └── main.css          # All styles and responsive design
│   ├── js/
│   │   ├── main.js           # Main JavaScript functionality
│   │   └── i18n.js           # Internationalization system
│   └── images/               # Image assets (add your own)
├── translations/             # Translation files (embedded in i18n.js)
└── README.md                 # This file
```

## Usage

### Local Development

1. **Open the landing page:**
   Simply open `index.html` in your web browser:
   ```bash
   # On Windows
   start landingpage/index.html

   # On macOS
   open landingpage/index.html

   # On Linux
   xdg-open landingpage/index.html
   ```

2. **Using a local server (recommended):**
   ```bash
   # Python 3
   cd landingpage
   python -m http.server 8080

   # Node.js (with http-server)
   npm install -g http-server
   cd landingpage
   http-server -p 8080

   # Then open http://localhost:8080 in your browser
   ```

### Integration with Main App

To integrate with your Flask application:

1. **Serve as static files:**
   ```python
   # In app.py or __init__.py
   from flask import send_from_directory

   @app.route('/')
   def landing_page():
       return send_from_directory('landingpage', 'index.html')

   @app.route('/assets/<path:filename>')
   def landing_assets(filename):
       return send_from_directory('landingpage/assets', filename)
   ```

2. **Or serve separately:**
   - Host the landing page on a separate domain/subdomain
   - Use a CDN for assets
   - Deploy to platforms like Netlify, Vercel, or GitHub Pages

## Customization

### Colors
Edit CSS variables in `assets/css/main.css`:
```css
:root {
    --primary: #1E40AF;        /* Main brand color */
    --secondary: #7C3AED;      /* Secondary color */
    --success: #10B981;        /* Success/verified color */
    /* ... more colors ... */
}
```

### Content
- **Text content**: Edit `data-i18n` values in `assets/js/i18n.js`
- **Images**: Add your images to `assets/images/`
- **Logo**: Replace the SVG logo in `index.html` (search for `logo-icon`)

### Translations
Add or modify translations in `assets/js/i18n.js`:
```javascript
const translations = {
    en: {
        "key": "English text"
    },
    es: {
        "key": "Spanish text"
    }
};
```

## Browser Support

- ✅ Chrome (latest)
- ✅ Firefox (latest)
- ✅ Safari (latest)
- ✅ Edge (latest)
- ✅ Mobile browsers (iOS Safari, Chrome Mobile)

## Dependencies

### External Libraries (loaded from CDN)
- **Google Fonts** - Inter font family
- **AOS** - Animate on Scroll library (v2.3.1)

No build process required! All dependencies are loaded via CDN.

## Performance

- **Page load time**: Target < 3 seconds
- **Lazy loading**: Images below the fold
- **Optimized animations**: GPU-accelerated CSS animations
- **Minification**: Consider minifying CSS/JS for production

## Accessibility

- ✅ Semantic HTML5 structure
- ✅ ARIA labels for interactive elements
- ✅ Keyboard navigation support
- ✅ Sufficient color contrast ratios (WCAG 2.1 AA)
- ✅ Focus indicators on interactive elements
- ✅ Alt text placeholders for images (add your own)

## SEO

### Meta Tags (already included)
- Title, description, and keywords
- Open Graph tags (add in production)
- Structured data/schema markup (add in production)

### Recommendations
1. Add actual images with descriptive alt text
2. Add Open Graph meta tags for social sharing
3. Add schema.org structured data for pricing
4. Create a sitemap.xml
5. Add robots.txt
6. Optimize images (WebP format, proper sizing)

## Production Checklist

Before deploying to production:

- [ ] Replace placeholder logo SVG with actual logo
- [ ] Add real product screenshots/images
- [ ] Update contact email if different
- [ ] Add Google Analytics or tracking code
- [ ] Add Open Graph meta tags
- [ ] Add favicon (multiple sizes)
- [ ] Minify CSS and JavaScript
- [ ] Optimize and compress images
- [ ] Test on all major browsers
- [ ] Test on mobile devices
- [ ] Run Lighthouse audit
- [ ] Enable HTTPS
- [ ] Add security headers
- [ ] Test language switching thoroughly
- [ ] Validate HTML/CSS
- [ ] Check all links work correctly

## License

© 2025 Invoice Processors. All rights reserved.

## Support

For questions or issues:
- Email: invoiceprocessors@gmail.com
- Include screenshots for visual issues
- Specify browser and device for compatibility issues
