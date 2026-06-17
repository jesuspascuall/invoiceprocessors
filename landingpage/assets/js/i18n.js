// ================================
// Internationalization (i18n)
// Language Switching System
// ================================

// Translation data
const translations = {
    en: {
        brand: "Invoice Processors",

        // Navigation
        "nav.how": "How it Works",
        "nav.features": "Features",
        "nav.pricing": "Pricing",
        "nav.faq": "FAQ",
        "nav.security": "Security",
        "nav.signin": "Sign In",
        "nav.getstarted": "Get Started",

        // Hero Section
        "hero.title": "Automate Your Invoice Data Extraction and Stop Manual Data Entry Forever.",
        "hero.title.main": "Automate Your Invoice Data Extraction",
        "hero.title.accent": "Stop Manual Data Entry Forever",
        "hero.subtitle": "Extract invoice data from PDF to Excel automatically with 98%+ accuracy. Save hours of manual data entry every week.",
        "hero.cta": "Start using free plan",
        "hero.trust.accuracy": "98%+ accuracy rate",
        "hero.trust.gdpr": "GDPR compliant",
        "hero.trust.formats": "20+ document formats",
        "hero.trust.language": "Multi-language support",

        // How It Works
        "how.title": "From PDF Upload to Excel Export in 3 Simple Steps",
        "how.step1.title": "Upload",
        "how.step1.desc": "Two ways to import: Drag & drop manually, or use a custom email address to send invoices directly.",
        "how.step2.title": "AI Processing & Verification",
        "how.step2.desc": "Our AI powered by Gemini 3 Vision extracts all key data: contact info, invoice details, line items, and totals. Smart validation highlights verified fields in green and flags fields needing review in red.",
        "how.step2.callout": "Automatic contact matching from your database",
        "how.step3.title": "Review & Export",
        "how.step3.desc": "Review processed invoices with confidence. Export to Excel with customizable columns or connect directly to your ERP system soon.",
        "how.step3.callout": "Choose which fields to include in exports",

        // Features
        "features.title": "Powerful Features for Modern Businesses",
        "features.ai.title": "AI-Powered Extraction",
        "features.ai.desc": "Extracts contact details, invoice data, line items, and totals automatically. Powered by Gemini 3 Vision for multi-modal document understanding.",
        "features.verification.title": "Smart Verification System",
        "features.verification.desc": "Automatic validation of extracted data against business rules. Visual indicators: green for verified fields, red for fields requiring review.",
        "features.contacts.title": "Intelligent Contact Management",
        "features.contacts.desc": "Automatically matches invoices to existing contacts using AI embeddings. Creates new contact records on the fly from invoice data.",
        "features.processors.title": "Multi-Processor Architecture",
        "features.processors.desc": "Organize invoices by department, company, or project. Each processor has isolated contacts and document collections.",
        "features.customization.title": "Customizable Field Extraction",
        "features.customization.desc": "Choose which fields to extract and create custom extracted fields.",
        "features.export.title": "Custom Excel Export",
        "features.export.desc": "Export with your choice of columns and order. Set custom date ranges and limits (up to 1000 invoices).",
        "features.multi_company.title": "Multi-Company Support",
        "features.multi_company.desc": "Register multiple Tax IDs. The system automatically detects the fiscal identity for each invoice.",
        "features.email_import.title": "Smart Email Import",
        "features.email_import.desc": "Import invoices via a custom email address for each processor. Suppliers send invoices there, and they are processed automatically.",
        "features.language.title": "Multi-language Support",
        "features.language.desc": "Interface available in English and Spanish. Processes invoices in any language.",
        "features.comingsoon.title": "Coming Soon",
        "features.comingsoon.erp": "Direct ERP Integration (Q2 2025)",
        "features.comingsoon.api": "Custom API Access (Q3 2025)",


        // Pricing
        "pricing.title": "Plans That Scale With Your Business",
        "pricing.subtitle": "Start with 10 free invoices per month. Upgrade anytime as your needs grow.",
        "pricing.slider.label": "Select your monthly invoice volume:",
        "pricing.slider.invoices": "invoices/month",
        "pricing.slider.recommended": "Recommended:",
        "pricing.slider.at": "at",
        "pricing.perInvoice": "/invoice",
        "pricing.period": "/month",
        "pricing.invoices": "invoices/month",
        "pricing.badge": "Most Popular",
        "pricing.free.name": "Free",
        "pricing.free.desc": "Freelancers & small businesses testing the platform",
        "pricing.bronze.name": "Bronze",
        "pricing.bronze.desc": "Small businesses with regular invoice flow",
        "pricing.silver.name": "Silver",
        "pricing.silver.desc": "Growing businesses",
        "pricing.gold.name": "Gold",
        "pricing.gold.desc": "Medium businesses with high volume",
        "pricing.platinum.name": "Platinum",
        "pricing.platinum.desc": "Large businesses",
        "pricing.diamond.name": "Diamond",
        "pricing.diamond.desc": "Enterprises",
        "pricing.cta.start": "Get Started",
        "pricing.cta.trial": "Start Trial",
        "pricing.allplans": "All Plans Include:",
        "pricing.features.ai": "AI-powered extraction with Gemini 3 Vision",
        "pricing.features.verification": "Smart verification system",
        "pricing.features.contacts": "Automatic contact matching & database",
        "pricing.features.export": "Excel export with custom columns",
        "pricing.features.processors": "Multi-processor support",
        "pricing.features.manual": "Manual invoice creation",
        "pricing.features.uptime": "99.9% uptime SLA",
        "pricing.features.support": "Email support",
        "pricing.features.gdpr": "GDPR compliance",
        "pricing.features.storage": "Secure cloud storage",
        "pricing.features.email_import": "Custom email import",
        "pricing.features.multi_identity": "Multi-identity matching",
        "pricing.guarantee.title": "30-Day Money-Back Guarantee",
        "pricing.guarantee.text": "Try any paid plan risk-free for 30 days. If you're not satisfied, get a full refund—no questions asked.",

        // Security
        "security.title": "Your Data is Safe With Us",
        "security.encryption.title": "Bank-Level Encryption",
        "security.encryption.desc": "Data encrypted in transit (TLS 1.3) and at rest (AES-256). Secure cloud storage with Supabase. No third-party data sharing.",
        "security.gdpr.title": "GDPR Compliant",
        "security.gdpr.desc": "Full GDPR compliance for EU businesses. Right to access, export, and delete your data. Data processing agreements available.",
        "security.soc2.title": "SOC 2 Infrastructure",
        "security.soc2.desc": "Hosted on enterprise-grade infrastructure. Regular security audits. 99.9% uptime SLA.",
        "security.rls.title": "Row-Level Security",
        "security.rls.desc": "Your data is isolated by owner and processor. Multi-tenant architecture with strict access controls. No cross-contamination between users.",

        // FAQ
        "faq.title": "Frequently Asked Questions",
        "faq.q1.question": "What file formats do you support?",
        "faq.q1.answer": "We support PDF, XML, and images (JPG, PNG, TIF, TIFF). You can upload invoices scanned from paper, digital PDFs, or even photos taken with your phone.",
        "faq.q2.question": "How accurate is the AI extraction?",
        "faq.q2.answer": "Our Gemini 3 Vision-powered system achieves 98%+ accuracy on standard invoices. The smart verification system flags any fields that need review, giving you confidence in the extracted data.",
        "faq.q3.question": "What happens to my documents?",
        "faq.q3.answer": "Documents are encrypted and stored securely in Supabase cloud storage. Only you can access your data. You can delete documents anytime.",
        "faq.q4.question": "Can I try it before paying?",
        "faq.q4.answer": "Yes! The Free plan includes 10 invoices per month forever—no credit card required. Upgrade when you're ready.",
        "faq.q5.question": "Can I cancel anytime?",
        "faq.q5.answer": "Absolutely. Cancel anytime from your account settings. If you cancel, you can continue using your current month's allocation until the period ends.",
        "faq.q6.question": "What languages does the interface support?",
        "faq.q6.answer": "Currently English and Spanish. The AI can process invoices in any language.",
        "faq.q7.question": "Is my data safe?",
        "faq.q7.answer": "Yes. We use bank-level encryption (AES-256), GDPR-compliant practices, and row-level security. Your data is isolated and never shared with third parties.",
        "faq.q8.question": "How can I contact you?",
        "faq.q8.answer": "Reach us anytime at invoiceprocessors@gmail.com for support or product questions.",

        // CTA
        "cta.title": "Ready to Transform Your Invoice Processing?",
        "cta.contact": "Contact us at",
        "cta.button": "Start Free Trial",
        "cta.badges.gdpr": "GDPR Compliant",
        "cta.badges.soc2": "SOC 2",
        "cta.badges.encrypted": "Encrypted",
        "cta.badges.uptime": "99.9% Uptime",

        // Footer
        "footer.product.title": "Product",
        "footer.product.features": "Features",
        "footer.product.pricing": "Pricing",
        "footer.product.docs": "Documentation",
        "footer.product.api": "API (Coming Soon)",
        "footer.company.title": "Company",
        "footer.company.about": "About Us",
        "footer.company.contact": "Contact",
        "footer.company.privacy": "Privacy Policy",
        "footer.company.terms": "Terms of Service",
        "footer.company.cookies": "Cookie Policy",
        "footer.support.title": "Support",
        "footer.support.help": "Help Center",
        "footer.support.faq": "FAQ",
        "footer.support.email": "Email Support",
        "footer.support.feedback": "Feedback & Suggestions",
        "footer.connect.title": "Connect",
        "footer.copyright": "© 2025 Invoice Processors. All rights reserved."
    },

    es: {
        brand: "Invoice Processors",

        // Navigation
        "nav.how": "Cómo Funciona",
        "nav.features": "Características",
        "nav.pricing": "Precios",
        "nav.faq": "Preguntas Frecuentes",
        "nav.security": "Seguridad",
        "nav.signin": "Iniciar Sesión",
        "nav.getstarted": "Comenzar",

        // Hero Section
        "hero.title": "Automatiza la extracción de datos de tus facturas y olvídate de la entrada manual para siempre.",
        "hero.title.main": "Automatiza la Extracción de Datos de tus Facturas",
        "hero.title.accent": "Olvídate de la Entrada Manual para Siempre",
        "hero.subtitle": "Extrae datos de facturas de PDF a Excel automáticamente con más del 98% de precisión. Ahorra horas de entrada manual de datos cada semana.",
        "hero.cta": "Comenzar con plan gratuito",
        "hero.trust.accuracy": "Más del 98% de precisión",
        "hero.trust.gdpr": "Cumple con GDPR",
        "hero.trust.formats": "Más de 20 formatos de documento",
        "hero.trust.language": "Soporte multiidioma",

        // How It Works
        "how.title": "De la Carga de PDF a la Exportación a Excel en 3 Simples Pasos",
        "how.step1.title": "Cargar",
        "how.step1.desc": "Dos formas de importar: Carga manual o utiliza una dirección de correo personalizada para enviar las facturas directamente.",
        "how.step2.title": "Procesamiento y Verificación con IA",
        "how.step2.desc": "Nuestra IA con Gemini 3 Vision extrae todos los datos clave: información de contacto, detalles de factura, líneas de artículos y totales. La validación inteligente resalta campos verificados en verde y marca campos que necesitan revisión en rojo.",
        "how.step2.callout": "Coincidencia automática de contactos desde tu base de datos",
        "how.step3.title": "Revisar y Exportar",
        "how.step3.desc": "Revisa facturas procesadas con confianza. Exporta a Excel con columnas personalizables o conéctate directamente a tu sistema ERP pronto.",
        "how.step3.callout": "Elige qué campos incluir en las exportaciones",

        // Features
        "features.title": "Potentes Características para Empresas Modernas",
        "features.ai.title": "Extracción con IA",
        "features.ai.desc": "Extrae detalles de contacto, datos de factura, líneas de artículos y totales automáticamente. Impulsado por Gemini 3 Vision para comprensión de documentos multi-modal.",
        "features.verification.title": "Sistema de Verificación Inteligente",
        "features.verification.desc": "Validación automática de datos extraídos contra reglas de negocio. Indicadores visuales: verde para campos verificados, rojo para campos que requieren revisión.",
        "features.contacts.title": "Gestión Inteligente de Contactos",
        "features.contacts.desc": "Coincide automáticamente facturas con contactos existentes usando embeddings de IA. Crea nuevos registros de contacto sobre la marcha desde datos de factura.",
        "features.processors.title": "Arquitectura Multi-Procesador",
        "features.processors.desc": "Organiza facturas por departamento, empresa o proyecto. Cada procesador tiene contactos y colecciones de documentos aislados.",
        "features.customization.title": "Extracción de Campos Personalizable",
        "features.customization.desc": "Elige qué campos extraer y crea campos de extracción personalizados.",
        "features.export.title": "Exportación Personalizada a Excel",
        "features.export.desc": "Exporta con tu elección de columnas y orden. Establece rangos de fechas personalizados y límites (hasta 1000 facturas).",
        "features.multi_company.title": "Soporte Multi-empresa",
        "features.multi_company.desc": "El sistema permite registrar varios CIF y detecta automáticamente la identidad fiscal de cada factura.",
        "features.email_import.title": "Importación Inteligente por Email",
        "features.email_import.desc": "Importa facturas desde una dirección de correo personalizada para cada procesador. Los proveedores envían ahí y se procesan automáticamente.",
        "features.language.title": "Soporte Multiidioma",
        "features.language.desc": "Interfaz disponible en inglés y español. Procesa facturas en cualquier idioma.",
        "features.comingsoon.title": "Próximamente",
        "features.comingsoon.erp": "Integración Directa con ERP (Q2 2025)",
        "features.comingsoon.api": "Acceso API Personalizado (Q3 2025)",


        // Pricing
        "pricing.title": "Planes que Crecen con Tu Negocio",
        "pricing.subtitle": "Comienza con 10 facturas gratis por mes. Actualiza en cualquier momento según crezcan tus necesidades.",
        "pricing.slider.label": "Selecciona tu volumen mensual de facturas:",
        "pricing.slider.invoices": "facturas/mes",
        "pricing.slider.recommended": "Recomendado:",
        "pricing.slider.at": "a",
        "pricing.perInvoice": "/factura",
        "pricing.period": "/mes",
        "pricing.invoices": "facturas/mes",
        "pricing.badge": "Más Popular",
        "pricing.free.name": "Gratis",
        "pricing.free.desc": "Autónomos y pequeñas empresas probando la plataforma",
        "pricing.bronze.name": "Bronce",
        "pricing.bronze.desc": "Pequeñas empresas con flujo regular de facturas",
        "pricing.silver.name": "Plata",
        "pricing.silver.desc": "Empresas en crecimiento",
        "pricing.gold.name": "Oro",
        "pricing.gold.desc": "Empresas medianas con alto volumen",
        "pricing.platinum.name": "Platino",
        "pricing.platinum.desc": "Grandes empresas",
        "pricing.diamond.name": "Diamante",
        "pricing.diamond.desc": "Corporaciones",
        "pricing.cta.start": "Comenzar",
        "pricing.cta.trial": "Iniciar Prueba",
        "pricing.allplans": "Todos los Planes Incluyen:",
        "pricing.features.ai": "Extracción con IA Gemini 3 Vision",
        "pricing.features.verification": "Sistema de verificación inteligente",
        "pricing.features.contacts": "Coincidencia automática de contactos y base de datos",
        "pricing.features.export": "Exportación a Excel con columnas personalizadas",
        "pricing.features.processors": "Soporte multi-procesador",
        "pricing.features.manual": "Creación manual de facturas",
        "pricing.features.uptime": "SLA de 99.9% de tiempo activo",
        "pricing.features.support": "Soporte por email",
        "pricing.features.gdpr": "Cumplimiento GDPR",
        "pricing.features.storage": "Almacenamiento seguro en la nube",
        "pricing.features.email_import": "Importación por email personalizada",
        "pricing.features.multi_identity": "Soporte multi-identidad",
        "pricing.guarantee.title": "Garantía de Devolución de Dinero de 30 Días",
        "pricing.guarantee.text": "Prueba cualquier plan de pago sin riesgo durante 30 días. Si no estás satisfecho, obtén un reembolso completo, sin preguntas.",

        // Security
        "security.title": "Tus Datos Están Seguros Con Nosotros",
        "security.encryption.title": "Encriptación de Nivel Bancario",
        "security.encryption.desc": "Datos encriptados en tránsito (TLS 1.3) y en reposo (AES-256). Almacenamiento seguro en la nube con Supabase. Sin compartir datos con terceros.",
        "security.gdpr.title": "Cumple con GDPR",
        "security.gdpr.desc": "Cumplimiento total de GDPR para empresas de la UE. Derecho a acceder, exportar y eliminar tus datos. Acuerdos de procesamiento de datos disponibles.",
        "security.soc2.title": "Infraestructura SOC 2",
        "security.soc2.desc": "Alojado en infraestructura de nivel empresarial. Auditorías de seguridad regulares. SLA de 99.9% de tiempo activo.",
        "security.rls.title": "Seguridad a Nivel de Fila",
        "security.rls.desc": "Tus datos están aislados por propietario y procesador. Arquitectura multi-tenant con controles de acceso estrictos. Sin contaminación cruzada entre usuarios.",

        // FAQ
        "faq.title": "Preguntas Frecuentes",
        "faq.q1.question": "¿Qué formatos de archivo soportan?",
        "faq.q1.answer": "Soportamos PDF, XML e imágenes (JPG, PNG, TIF, TIFF). Puedes cargar facturas escaneadas desde papel, PDFs digitales o incluso fotos tomadas con tu teléfono.",
        "faq.q2.question": "¿Qué tan precisa es la extracción de IA?",
        "faq.q2.answer": "Nuestro sistema impulsado por Gemini 3 Vision alcanza más del 98% de precisión en facturas estándar. El sistema de verificación inteligente marca cualquier campo que necesite revisión, dándote confianza en los datos extraídos.",
        "faq.q3.question": "¿Qué pasa con mis documentos?",
        "faq.q3.answer": "Los documentos están encriptados y almacenados de forma segura en el almacenamiento en la nube de Supabase. Solo tú puedes acceder a tus datos. Puedes eliminar documentos en cualquier momento.",
        "faq.q4.question": "¿Puedo probarlo antes de pagar?",
        "faq.q4.answer": "¡Sí! El plan Gratis incluye 10 facturas por mes para siempre, sin necesidad de tarjeta de crédito. Actualiza cuando estés listo.",
        "faq.q5.question": "¿Puedo cancelar en cualquier momento?",
        "faq.q5.answer": "Absolutamente. Cancela en cualquier momento desde la configuración de tu cuenta. Si cancelas, puedes continuar usando tu asignación del mes actual hasta que termine el período.",
        "faq.q6.question": "¿Qué idiomas soporta la interfaz?",
        "faq.q6.answer": "Actualmente inglés y español. La IA puede procesar facturas en cualquier idioma.",
        "faq.q7.question": "¿Están seguros mis datos?",
        "faq.q7.answer": "Sí. Usamos encriptación de nivel bancario (AES-256), prácticas conformes a GDPR y seguridad a nivel de fila. Tus datos están aislados y nunca se comparten con terceros.",
        "faq.q8.question": "¿Cómo puedo contactarlos?",
        "faq.q8.answer": "Escríbenos cuando quieras a invoiceprocessors@gmail.com para soporte o preguntas sobre el producto.",

        // CTA
        "cta.title": "¿Listo para Transformar Tu Procesamiento de Facturas?",
        "cta.contact": "Contáctanos en",
        "cta.button": "Probar Gratis",
        "cta.badges.gdpr": "Cumple con GDPR",
        "cta.badges.soc2": "SOC 2",
        "cta.badges.encrypted": "Encriptado",
        "cta.badges.uptime": "99.9% de Tiempo Activo",

        // Footer
        "footer.product.title": "Producto",
        "footer.product.features": "Características",
        "footer.product.pricing": "Precios",
        "footer.product.docs": "Documentación",
        "footer.product.api": "API (Próximamente)",
        "footer.company.title": "Empresa",
        "footer.company.about": "Sobre Nosotros",
        "footer.company.contact": "Contacto",
        "footer.company.privacy": "Política de Privacidad",
        "footer.company.terms": "Términos de Servicio",
        "footer.company.cookies": "Política de Cookies",
        "footer.support.title": "Soporte",
        "footer.support.help": "Centro de Ayuda",
        "footer.support.faq": "Preguntas Frecuentes",
        "footer.support.email": "Soporte por Email",
        "footer.support.feedback": "Comentarios y Sugerencias",
        "footer.connect.title": "Conectar",
        "footer.copyright": "© 2025 Invoice Processors. Todos los derechos reservados."
    }
};

// ================================
// Language Management
// ================================

class LanguageManager {
    constructor() {
        this.currentLanguage = this.getStoredLanguage() || this.detectBrowserLanguage();
        this.init();
    }

    init() {
        // Set initial language
        this.setLanguage(this.currentLanguage, false);

        // Setup language selector
        const languageSelector = document.getElementById('language-selector');
        if (languageSelector) {
            languageSelector.value = this.currentLanguage;

            languageSelector.addEventListener('change', (e) => {
                this.setLanguage(e.target.value);
            });
        }
    }

    getStoredLanguage() {
        return localStorage.getItem('preferredLanguage');
    }

    detectBrowserLanguage() {
        const browserLang = navigator.language || navigator.userLanguage;
        return browserLang.startsWith('es') ? 'es' : 'en';
    }

    setLanguage(lang, saveToStorage = true) {
        if (!translations[lang]) {
            console.warn(`Language ${lang} not found, defaulting to English`);
            lang = 'en';
        }

        this.currentLanguage = lang;

        if (saveToStorage) {
            localStorage.setItem('preferredLanguage', lang);
        }

        // Update document language attribute
        document.documentElement.lang = lang;

        // Translate all elements
        this.translatePage();

        // Dispatch custom event for language change
        window.dispatchEvent(new CustomEvent('languageChanged', {
            detail: { language: lang }
        }));
    }

    translatePage() {
        const elements = document.querySelectorAll('[data-i18n]');

        elements.forEach(element => {
            const key = element.getAttribute('data-i18n');
            const translation = this.getTranslation(key);

            if (translation) {
                // Check if it's an input placeholder
                if (element.tagName === 'INPUT' || element.tagName === 'TEXTAREA') {
                    element.placeholder = translation;
                } else {
                    element.textContent = translation;
                }
            } else {
                console.warn(`Translation missing for key: ${key} in language: ${this.currentLanguage}`);
            }
        });
    }

    getTranslation(key) {
        const keys = key.split('.');
        let translation = translations[this.currentLanguage];

        for (const k of keys) {
            if (translation && translation[k]) {
                translation = translation[k];
            } else {
                // Fallback to full key lookup
                translation = translations[this.currentLanguage][key];
                break;
            }
        }

        return translation || key;
    }

    getCurrentLanguage() {
        return this.currentLanguage;
    }

    getAvailableLanguages() {
        return Object.keys(translations);
    }
}

// ================================
// Initialize Language Manager
// ================================

let languageManager;

document.addEventListener('DOMContentLoaded', function () {
    languageManager = new LanguageManager();

    // Listen for language changes
    window.addEventListener('languageChanged', function (e) {
        console.log('Language changed to:', e.detail.language);

        // Re-initialize AOS animations if needed
        if (typeof AOS !== 'undefined') {
            AOS.refresh();
        }
    });
});

// Export for use in other scripts
window.getTranslation = function (key) {
    return languageManager ? languageManager.getTranslation(key) : key;
};

window.setLanguage = function (lang) {
    if (languageManager) {
        languageManager.setLanguage(lang);
    }
};

window.getCurrentLanguage = function () {
    return languageManager ? languageManager.getCurrentLanguage() : 'en';
};
