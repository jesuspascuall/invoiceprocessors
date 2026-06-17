// ================================
// Main JavaScript for Landing Page
// ================================

document.addEventListener('DOMContentLoaded', function() {
    // Initialize AOS (Animate on Scroll)
    AOS.init({
        duration: 800,
        easing: 'ease-in-out',
        once: true,
        offset: 100
    });

    // ================================
    // Floating Particles System
    // ================================
    const canvas = document.getElementById('particles-canvas');
    if (canvas) {
        const ctx = canvas.getContext('2d');
        let particles = [];
        let animationId;

        // Resize canvas to match parent
        function resizeCanvas() {
            const hero = canvas.parentElement;
            canvas.width = hero.offsetWidth;
            canvas.height = hero.offsetHeight;
        }

        resizeCanvas();
        window.addEventListener('resize', debounce(resizeCanvas, 250));

        // Particle class representing data points
        class Particle {
            constructor() {
                this.reset();
            }

            reset() {
                this.x = Math.random() * canvas.width;
                this.y = Math.random() * canvas.height;
                this.size = Math.random() * 3 + 1;
                this.speedX = (Math.random() - 0.5) * 0.5;
                this.speedY = (Math.random() - 0.5) * 0.5;
                this.opacity = Math.random() * 0.5 + 0.2;

                // Data-themed colors: purples, pinks, cyans
                const colors = [
                    'rgba(139, 92, 246, ',  // Purple
                    'rgba(236, 72, 153, ',  // Pink
                    'rgba(6, 182, 212, ',   // Cyan
                    'rgba(59, 130, 246, ',  // Blue
                    'rgba(16, 185, 129, '   // Green
                ];
                this.color = colors[Math.floor(Math.random() * colors.length)];

                // Some particles are "data chunks" - represented as small rectangles
                this.isDataChunk = Math.random() > 0.7;
                this.rotation = Math.random() * Math.PI * 2;
                this.rotationSpeed = (Math.random() - 0.5) * 0.02;
            }

            update() {
                this.x += this.speedX;
                this.y += this.speedY;
                this.rotation += this.rotationSpeed;

                // Slight drift toward center-right (data flow direction)
                this.speedX += 0.001;

                // Wrap around screen
                if (this.x > canvas.width + 10) this.x = -10;
                if (this.x < -10) this.x = canvas.width + 10;
                if (this.y > canvas.height + 10) this.y = -10;
                if (this.y < -10) this.y = canvas.height + 10;

                // Subtle opacity pulsing
                this.opacity += Math.sin(Date.now() * 0.001 + this.x) * 0.002;
                this.opacity = Math.max(0.1, Math.min(0.6, this.opacity));
            }

            draw() {
                ctx.save();
                ctx.translate(this.x, this.y);
                ctx.rotate(this.rotation);
                ctx.globalAlpha = this.opacity;

                if (this.isDataChunk) {
                    // Draw as small data rectangle
                    ctx.fillStyle = this.color + this.opacity + ')';
                    ctx.fillRect(-this.size, -this.size * 0.5, this.size * 2, this.size);
                } else {
                    // Draw as circle
                    ctx.beginPath();
                    ctx.arc(0, 0, this.size, 0, Math.PI * 2);
                    ctx.fillStyle = this.color + this.opacity + ')';
                    ctx.fill();
                }

                ctx.restore();
            }
        }

        // Create particles
        function initParticles() {
            particles = [];
            const particleCount = Math.min(80, Math.floor(canvas.width * canvas.height / 15000));
            for (let i = 0; i < particleCount; i++) {
                particles.push(new Particle());
            }
        }

        // Draw connections between nearby particles
        function drawConnections() {
            const maxDistance = 120;
            for (let i = 0; i < particles.length; i++) {
                for (let j = i + 1; j < particles.length; j++) {
                    const dx = particles[i].x - particles[j].x;
                    const dy = particles[i].y - particles[j].y;
                    const distance = Math.sqrt(dx * dx + dy * dy);

                    if (distance < maxDistance) {
                        const opacity = (1 - distance / maxDistance) * 0.15;
                        ctx.beginPath();
                        ctx.moveTo(particles[i].x, particles[i].y);
                        ctx.lineTo(particles[j].x, particles[j].y);
                        ctx.strokeStyle = `rgba(139, 92, 246, ${opacity})`;
                        ctx.lineWidth = 0.5;
                        ctx.stroke();
                    }
                }
            }
        }

        // Animation loop
        function animate() {
            ctx.clearRect(0, 0, canvas.width, canvas.height);

            drawConnections();

            particles.forEach(particle => {
                particle.update();
                particle.draw();
            });

            animationId = requestAnimationFrame(animate);
        }

        initParticles();
        animate();

        // Pause animation when not visible (performance)
        const observer = new IntersectionObserver((entries) => {
            entries.forEach(entry => {
                if (entry.isIntersecting) {
                    if (!animationId) animate();
                } else {
                    cancelAnimationFrame(animationId);
                    animationId = null;
                }
            });
        });
        observer.observe(canvas);
    }

    // ================================
    // Scroll Progress Indicator
    // ================================
    const scrollProgress = document.getElementById('scroll-progress');

    function updateScrollProgress() {
        const scrollTop = window.pageYOffset;
        const docHeight = document.documentElement.scrollHeight - window.innerHeight;
        const scrollPercent = (scrollTop / docHeight) * 100;

        if (scrollProgress) {
            scrollProgress.style.width = scrollPercent + '%';
        }
    }

    window.addEventListener('scroll', throttle(updateScrollProgress, 10));

    // ================================
    // Navbar Scroll Effect
    // ================================
    const navbar = document.getElementById('navbar');
    let lastScroll = 0;

    window.addEventListener('scroll', function() {
        const currentScroll = window.pageYOffset;

        if (currentScroll > 50) {
            navbar.classList.add('scrolled');
        } else {
            navbar.classList.remove('scrolled');
        }

        lastScroll = currentScroll;
    });

    // ================================
    // Mobile Menu Toggle
    // ================================
    const hamburger = document.getElementById('hamburger');
    const mobileMenu = document.getElementById('mobile-menu');

    if (hamburger && mobileMenu) {
        hamburger.addEventListener('click', function() {
            mobileMenu.classList.toggle('active');
            hamburger.classList.toggle('active');
        });

        // Close mobile menu when clicking on a link
        const mobileLinks = mobileMenu.querySelectorAll('a');
        mobileLinks.forEach(link => {
            link.addEventListener('click', function() {
                mobileMenu.classList.remove('active');
                hamburger.classList.remove('active');
            });
        });

        // Close mobile menu when clicking outside
        document.addEventListener('click', function(event) {
            const isClickInsideMenu = mobileMenu.contains(event.target);
            const isClickOnHamburger = hamburger.contains(event.target);

            if (!isClickInsideMenu && !isClickOnHamburger && mobileMenu.classList.contains('active')) {
                mobileMenu.classList.remove('active');
                hamburger.classList.remove('active');
            }
        });
    }

    // ================================
    // Sync Language Selectors (Desktop & Mobile)
    // ================================
    const languageSelector = document.getElementById('language-selector');
    const languageSelectorMobile = document.getElementById('language-selector-mobile');

    if (languageSelector && languageSelectorMobile) {
        // Sync mobile to desktop
        languageSelectorMobile.addEventListener('change', function() {
            languageSelector.value = this.value;
            // Trigger change event on desktop selector for i18n
            languageSelector.dispatchEvent(new Event('change'));
        });

        // Sync desktop to mobile
        languageSelector.addEventListener('change', function() {
            languageSelectorMobile.value = this.value;
        });
    }

    // ================================
    // Smooth Scroll for Anchor Links
    // ================================
    document.querySelectorAll('a[href^="#"]').forEach(anchor => {
        anchor.addEventListener('click', function(e) {
            e.preventDefault();

            const targetId = this.getAttribute('href');
            if (targetId === '#') return;

            const targetElement = document.querySelector(targetId);
            if (targetElement) {
                const navbarHeight = navbar.offsetHeight;
                const targetPosition = targetElement.getBoundingClientRect().top + window.pageYOffset - navbarHeight;

                window.scrollTo({
                    top: targetPosition,
                    behavior: 'smooth'
                });
            }
        });
    });

    // ================================
    // FAQ Accordion
    // ================================
    const faqItems = document.querySelectorAll('.faq-item');

    faqItems.forEach(item => {
        const question = item.querySelector('.faq-question');

        question.addEventListener('click', function() {
            // Close all other items
            faqItems.forEach(otherItem => {
                if (otherItem !== item && otherItem.classList.contains('active')) {
                    otherItem.classList.remove('active');
                }
            });

            // Toggle current item
            item.classList.toggle('active');
        });
    });

    // ================================
    // Animated Counter (for statistics)
    // ================================
    function animateCounter(element, target, duration = 2000) {
        let start = 0;
        const increment = target / (duration / 16); // 60 FPS

        const timer = setInterval(() => {
            start += increment;
            if (start >= target) {
                element.textContent = target;
                clearInterval(timer);
            } else {
                element.textContent = Math.floor(start);
            }
        }, 16);
    }

    // Observer for counter animation
    const counterObserver = new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            if (entry.isIntersecting && !entry.target.classList.contains('counted')) {
                const target = parseInt(entry.target.dataset.count);
                animateCounter(entry.target, target);
                entry.target.classList.add('counted');
            }
        });
    }, { threshold: 0.5 });

    // Observe all elements with data-count attribute
    document.querySelectorAll('[data-count]').forEach(counter => {
        counterObserver.observe(counter);
    });

    // ================================
    // Pricing Card Hover Effect
    // ================================
    const pricingCards = document.querySelectorAll('.pricing-card');

    pricingCards.forEach(card => {
        card.addEventListener('mouseenter', function() {
            // Add subtle scale animation
            this.style.transition = 'all 0.3s ease';
        });
    });

    // ================================
    // Invoice Volume Slider (Discrete Plans)
    // ================================
    const invoiceSlider = document.getElementById('invoice-slider');
    const sliderValueDisplay = document.getElementById('slider-value-display');
    const recommendedPlan = document.getElementById('recommended-plan');
    const sliderLabels = document.querySelectorAll('.slider-labels span');

    // Plans with discrete invoice values
    const plans = [
        { name: 'Free', invoices: 10, price: 0 },
        { name: 'Bronze', invoices: 50, price: 19.99 },
        { name: 'Silver', invoices: 100, price: 34.99 },
        { name: 'Gold', invoices: 250, price: 54.99 },
        { name: 'Platinum', invoices: 500, price: 69.99 },
        { name: 'Diamond', invoices: 1000, price: 99.99 }
    ];

    function updateRecommendation() {
        if (!invoiceSlider || !sliderValueDisplay || !recommendedPlan) return;

        // Slider value is index (0-5) mapping to plans array
        const planIndex = parseInt(invoiceSlider.value);
        const plan = plans[planIndex];

        // Update displayed invoice count
        sliderValueDisplay.textContent = plan.invoices;

        // Update recommendation text with translations
        const recommendedText = window.getTranslation ? window.getTranslation('pricing.slider.recommended') : 'Recommended:';
        const atText = window.getTranslation ? window.getTranslation('pricing.slider.at') : 'at';
        const periodText = window.getTranslation ? window.getTranslation('pricing.period') : '/month';
        recommendedPlan.innerHTML = `${recommendedText} <strong>${plan.name} Plan</strong> ${atText} <strong>€${plan.price.toFixed(2)}${periodText}</strong>`;

        // Highlight active label
        sliderLabels.forEach((label, index) => {
            if (index === planIndex) {
                label.classList.add('active');
            } else {
                label.classList.remove('active');
            }
        });

        // Highlight the recommended card
        pricingCards.forEach(card => {
            const cardPlan = card.dataset.plan;
            if (cardPlan === plan.name.toLowerCase()) {
                card.classList.add('slider-recommended');
            } else {
                card.classList.remove('slider-recommended');
            }
        });
    }

    if (invoiceSlider) {
        invoiceSlider.addEventListener('input', updateRecommendation);
        // Initial update
        updateRecommendation();

        // Make labels clickable to select plan
        sliderLabels.forEach((label, index) => {
            label.addEventListener('click', function() {
                invoiceSlider.value = index;
                updateRecommendation();
            });
        });

        // Update recommendation when language changes
        window.addEventListener('languageChanged', updateRecommendation);
    }

    // ================================
    // Form Validation (if needed)
    // ================================
    const forms = document.querySelectorAll('form');

    forms.forEach(form => {
        form.addEventListener('submit', function(e) {
            const inputs = form.querySelectorAll('input[required], textarea[required]');
            let isValid = true;

            inputs.forEach(input => {
                if (!input.value.trim()) {
                    isValid = false;
                    input.classList.add('error');
                } else {
                    input.classList.remove('error');
                }
            });

            if (!isValid) {
                e.preventDefault();
                alert('Please fill in all required fields.');
            }
        });
    });

    // ================================
    // Lazy Loading Images
    // ================================
    const images = document.querySelectorAll('img[data-src]');

    const imageObserver = new IntersectionObserver((entries) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                const img = entry.target;
                img.src = img.dataset.src;
                img.removeAttribute('data-src');
                imageObserver.unobserve(img);
            }
        });
    });

    images.forEach(img => imageObserver.observe(img));

    // ================================
    // Back to Top Button (Optional)
    // ================================
    const backToTopBtn = document.getElementById('back-to-top');

    if (backToTopBtn) {
        window.addEventListener('scroll', function() {
            if (window.pageYOffset > 300) {
                backToTopBtn.style.display = 'flex';
            } else {
                backToTopBtn.style.display = 'none';
            }
        });

        backToTopBtn.addEventListener('click', function() {
            window.scrollTo({
                top: 0,
                behavior: 'smooth'
            });
        });
    }

    // ================================
    // Detect External Links
    // ================================
    const externalLinks = document.querySelectorAll('a[href^="http"]');

    externalLinks.forEach(link => {
        if (!link.href.includes(window.location.hostname)) {
            link.setAttribute('target', '_blank');
            link.setAttribute('rel', 'noopener noreferrer');
        }
    });

    // ================================
    // Console Welcome Message
    // ================================
    console.log('%c👋 Welcome to Invoice Processor!', 'font-size: 20px; font-weight: bold; color: #1E40AF;');
    console.log('%cInterested in working with us? Contact us at invoiceprocessors@gmail.com', 'font-size: 14px; color: #6B7280;');

    // ================================
    // Performance Monitoring (Optional)
    // ================================
    if (window.performance) {
        window.addEventListener('load', function() {
            setTimeout(() => {
                const perfData = window.performance.timing;
                const pageLoadTime = perfData.loadEventEnd - perfData.navigationStart;
                console.log(`Page loaded in ${pageLoadTime}ms`);
            }, 0);
        });
    }

    // ================================
    // Initialize Tooltips (if using a library)
    // ================================
    const tooltips = document.querySelectorAll('[data-tooltip]');

    tooltips.forEach(element => {
        element.addEventListener('mouseenter', function() {
            const tooltipText = this.dataset.tooltip;
            const tooltip = document.createElement('div');
            tooltip.className = 'tooltip';
            tooltip.textContent = tooltipText;
            document.body.appendChild(tooltip);

            const rect = this.getBoundingClientRect();
            tooltip.style.left = rect.left + (rect.width / 2) - (tooltip.offsetWidth / 2) + 'px';
            tooltip.style.top = rect.top - tooltip.offsetHeight - 8 + 'px';

            this._tooltip = tooltip;
        });

        element.addEventListener('mouseleave', function() {
            if (this._tooltip) {
                this._tooltip.remove();
                delete this._tooltip;
            }
        });
    });

    // ================================
    // Cookie Consent (Optional)
    // ================================
    const cookieConsent = localStorage.getItem('cookieConsent');

    if (!cookieConsent) {
        // Show cookie banner if needed
        // For now, just log
        console.log('Cookie consent not set');
    }

    // ================================
    // Track CTA Clicks (Analytics)
    // ================================
    const ctaButtons = document.querySelectorAll('.btn-primary, .btn-outline');

    ctaButtons.forEach(btn => {
        btn.addEventListener('click', function() {
            const btnText = this.textContent.trim();
            const btnHref = this.getAttribute('href') || 'no-href';

            // Send to analytics if available
            if (typeof gtag !== 'undefined') {
                gtag('event', 'cta_click', {
                    'event_category': 'engagement',
                    'event_label': btnText,
                    'value': btnHref
                });
            }

            console.log('CTA clicked:', btnText, btnHref);
        });
    });

    // ================================
    // Detect Browser and Add Class
    // ================================
    const userAgent = navigator.userAgent;
    const html = document.documentElement;

    if (userAgent.includes('Chrome')) {
        html.classList.add('chrome');
    } else if (userAgent.includes('Firefox')) {
        html.classList.add('firefox');
    } else if (userAgent.includes('Safari')) {
        html.classList.add('safari');
    } else if (userAgent.includes('Edge')) {
        html.classList.add('edge');
    }

    // ================================
    // Parallax Effect (Subtle)
    // ================================
    window.addEventListener('scroll', function() {
        const scrolled = window.pageYOffset;
        const parallaxElements = document.querySelectorAll('.parallax');

        parallaxElements.forEach(element => {
            const speed = element.dataset.speed || 0.5;
            element.style.transform = `translateY(${scrolled * speed}px)`;
        });

        // Hero parallax effect
        const hero = document.querySelector('.hero');
        if (hero && scrolled < hero.offsetHeight) {
            const heroContent = hero.querySelector('.container');
            if (heroContent) {
                heroContent.style.transform = `translateY(${scrolled * 0.3}px)`;
                heroContent.style.opacity = 1 - (scrolled / hero.offsetHeight) * 0.5;
            }
        }
    });

    // ================================
    // Button Ripple Effect
    // ================================
    const buttons = document.querySelectorAll('.btn');

    buttons.forEach(button => {
        button.addEventListener('click', function(e) {
            const rect = button.getBoundingClientRect();
            const x = e.clientX - rect.left;
            const y = e.clientY - rect.top;

            const ripple = document.createElement('span');
            ripple.classList.add('ripple');
            ripple.style.left = x + 'px';
            ripple.style.top = y + 'px';
            ripple.style.width = ripple.style.height = Math.max(rect.width, rect.height) + 'px';

            button.appendChild(ripple);

            setTimeout(() => {
                ripple.remove();
            }, 600);
        });
    });

    // ================================
    // Feature Card 3D Tilt Effect
    // ================================
    const featureCards = document.querySelectorAll('.feature-card');

    featureCards.forEach(card => {
        card.addEventListener('mousemove', function(e) {
            const rect = card.getBoundingClientRect();
            const x = e.clientX - rect.left;
            const y = e.clientY - rect.top;

            const centerX = rect.width / 2;
            const centerY = rect.height / 2;

            const rotateX = (y - centerY) / 20;
            const rotateY = (centerX - x) / 20;

            card.style.transform = `translateY(-8px) rotateX(${rotateX}deg) rotateY(${rotateY}deg)`;
        });

        card.addEventListener('mouseleave', function() {
            card.style.transform = 'translateY(0) rotateX(0) rotateY(0)';
        });
    });

    // ================================
    // Print-Friendly Version
    // ================================
    window.addEventListener('beforeprint', function() {
        // Expand all FAQ items for printing
        faqItems.forEach(item => {
            item.classList.add('active');
        });
    });

    window.addEventListener('afterprint', function() {
        // Collapse all FAQ items after printing
        faqItems.forEach(item => {
            item.classList.remove('active');
        });
    });
});

// ================================
// Utility Functions
// ================================

// Debounce function for performance
function debounce(func, wait) {
    let timeout;
    return function executedFunction(...args) {
        const later = () => {
            clearTimeout(timeout);
            func(...args);
        };
        clearTimeout(timeout);
        timeout = setTimeout(later, wait);
    };
}

// Throttle function for performance
function throttle(func, limit) {
    let inThrottle;
    return function(...args) {
        if (!inThrottle) {
            func.apply(this, args);
            inThrottle = true;
            setTimeout(() => inThrottle = false, limit);
        }
    };
}

// Check if element is in viewport
function isInViewport(element) {
    const rect = element.getBoundingClientRect();
    return (
        rect.top >= 0 &&
        rect.left >= 0 &&
        rect.bottom <= (window.innerHeight || document.documentElement.clientHeight) &&
        rect.right <= (window.innerWidth || document.documentElement.clientWidth)
    );
}

// Generate unique ID
function generateId(prefix = 'id') {
    return `${prefix}-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
}

// Format number with commas
function formatNumber(num) {
    return num.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

// Export functions for use in other scripts
window.landingPageUtils = {
    debounce,
    throttle,
    isInViewport,
    generateId,
    formatNumber
};
