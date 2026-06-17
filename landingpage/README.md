# Invoice Processors — Landing Page

Marketing landing page for Invoice Processors.

## What is this?

It is the product's public marketing site: a static single-page website that
explains what Invoice Processors does, how it works, its features, the pricing
plans and the frequently asked questions. From it, visitors can go to the
application (`app.invoiceprocessors.com`) to sign up or sign in.

It is built only with **HTML, CSS and JavaScript**, with no frameworks or build
process. It includes **English/Spanish** language support and a responsive
design (mobile, tablet and desktop).

## Folder structure

```
landingpage/
├── index.html              # The full page
├── start.bat               # Quick server launcher (Windows)
├── README.md               # This file
└── assets/
    ├── css/
    │   └── main.css        # All styles and the responsive design
    ├── js/
    │   ├── main.js         # Interactivity (menu, scroll, FAQ, animations)
    │   └── i18n.js         # EN/ES translations (embedded text)
    └── images/
        └── logo.ico        # Logo / favicon
```

## How to open it from the terminal

After cloning or running `git pull` on the full repository, open a terminal at
the **repository root** (`invoiceprocessors`) and follow the steps for your
system. The page needs a local server: always open it via
`http://localhost:8080` and **not** by opening the `index.html` file directly.

Requirement: have **Python 3** installed (`python --version`).

### Windows (PowerShell)

```powershell
cd public\landingpage
python -m http.server 8080
```

> Alternative: double-click `start.bat` inside `public\landingpage`,
> which runs the same server.

### macOS / Linux

```bash
cd public/landingpage
python3 -m http.server 8080
```

Then open in your browser: **http://localhost:8080**

To stop the server press `Ctrl + C` in the terminal.

## Supported browsers

Chrome, Firefox, Safari, Edge (latest versions) and mobile browsers
(iOS Safari, Chrome Mobile).

## Support

- Email: invoiceprocessors@gmail.com

© 2025 Invoice Processors. All rights reserved.
