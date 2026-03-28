// ============================================
//  UNFOLDAI — MAIN JS (Fixed Mermaid Graph)
// ============================================

let currentGraphZoom = 1;
let mermaidInitialized = false;

document.addEventListener('DOMContentLoaded', () => {
    initSlider();
    initFormSubmit();
    initParticles();

    // Initialize mermaid with proper config
    configureMermaid();
});


// ===============================
//  MERMAID CONFIG + RENDER
// ===============================
function configureMermaid() {
    if (typeof mermaid === 'undefined') {
        console.error('Mermaid library not loaded');
        return;
    }

    mermaid.initialize({
        startOnLoad: false,
        theme: 'dark',
        themeVariables: {
            primaryColor: '#6366f1',
            primaryTextColor: '#f0f1f7',
            primaryBorderColor: '#818cf8',
            lineColor: '#6b7280',
            secondaryColor: '#1e1b4b',
            tertiaryColor: '#141730',
            background: '#0c0e18',
            mainBkg: '#1a1e3a',
            nodeBorder: '#818cf8',
            clusterBkg: 'transparent',
            clusterBorder: '#4b5563',
            titleColor: '#f0f1f7',
            edgeLabelBackground: '#141730',
            nodeTextColor: '#f0f1f7'
        },
        flowchart: {
            htmlLabels: true,
            curve: 'basis',
            padding: 15,
            nodeSpacing: 50,
            rankSpacing: 60,
            useMaxWidth: false
        },
        securityLevel: 'loose',
        logLevel: 'error'
    });

    mermaidInitialized = true;
    console.log('Mermaid configured');

    // Try initial render
    tryRenderMermaid();
}


function tryRenderMermaid() {
    const sourceEl = document.getElementById('mermaidSource');
    if (!sourceEl) return;

    const code = sourceEl.textContent.trim();
    if (!code || code.length < 10) {
        console.log('No mermaid code found');
        return;
    }

    console.log('Mermaid code found, length:', code.length);
    renderMermaidCode(code);
}


function renderMermaidCode(code) {
    if (!mermaidInitialized) {
        console.warn('Mermaid not initialized yet');
        setTimeout(() => renderMermaidCode(code), 500);
        return;
    }

    const wrapper = document.getElementById('mermaidWrapper');
    if (!wrapper) {
        console.error('mermaidWrapper element not found');
        return;
    }

    // Clear previous content
    wrapper.innerHTML = '';

    // Create unique ID for this render
    const graphId = 'mermaid_' + Date.now();

    // Use mermaid.render() which returns SVG string
    mermaid.render(graphId, code)
        .then(result => {
            wrapper.innerHTML = result.svg;
            console.log('Mermaid rendered successfully');

            // Add click handlers to nodes
            setTimeout(addNodeClickHandlers, 200);
        })
        .catch(err => {
            console.error('Mermaid render error:', err);

            // Show error with raw code
            wrapper.innerHTML = `
                <div style="padding: 24px;">
                    <div style="color: #f43f5e; margin-bottom: 16px; display: flex; align-items: center; gap: 8px;">
                        <i class="fas fa-triangle-exclamation"></i>
                        <span>Graph rendering failed</span>
                    </div>
                    <div style="color: #8e93b0; font-size: 0.82rem; margin-bottom: 12px;">
                        Error: ${escapeHTML(String(err.message || err))}
                    </div>
                    <details style="color: #8e93b0;">
                        <summary style="cursor: pointer; color: #818cf8; font-size: 0.82rem; margin-bottom: 8px;">
                            Show raw mermaid code
                        </summary>
                        <pre style="padding: 14px; background: #141730; border: 1px solid rgba(255,255,255,0.06); border-radius: 8px; overflow-x: auto; font-size: 0.75rem; line-height: 1.6; color: #c8cbdb; white-space: pre-wrap; font-family: 'JetBrains Mono', monospace;">${escapeHTML(code)}</pre>
                    </details>
                </div>
            `;
        });
}


function addNodeClickHandlers() {
    const wrapper = document.getElementById('mermaidWrapper');
    if (!wrapper) return;

    // Mermaid renders nodes as <g> elements with class "node"
    const nodes = wrapper.querySelectorAll('.node');
    console.log('Found', nodes.length, 'graph nodes');

    nodes.forEach(node => {
        node.style.cursor = 'pointer';

        node.addEventListener('click', () => {
            // Extract text from the node
            const labelEl = node.querySelector('.nodeLabel') ||
                           node.querySelector('span') ||
                           node.querySelector('text') ||
                           node.querySelector('foreignObject div');

            if (labelEl) {
                const label = labelEl.textContent.trim();
                console.log('Node clicked:', label);

                // Try exact match first
                let chip = document.querySelector(`.chip[data-concept="${label}"]`);

                // Try partial match
                if (!chip) {
                    const allChips = document.querySelectorAll('.chip[data-concept]');
                    for (const c of allChips) {
                        const conceptName = c.dataset.concept;
                        if (conceptName && (
                            label.toLowerCase().includes(conceptName.toLowerCase().substring(0, 10)) ||
                            conceptName.toLowerCase().includes(label.toLowerCase().substring(0, 10))
                        )) {
                            chip = c;
                            break;
                        }
                    }
                }

                if (chip) {
                    exploreConcept(chip);
                }
            }
        });

        // Hover effects
        node.addEventListener('mouseenter', () => {
            node.style.filter = 'brightness(1.3) drop-shadow(0 0 10px rgba(99,102,241,0.5))';
            node.style.transition = 'filter 0.2s ease';
        });
        node.addEventListener('mouseleave', () => {
            node.style.filter = '';
        });
    });
}


// ===============================
//  GRAPH CONTROLS
// ===============================
function zoomGraph(action) {
    const wrapper = document.getElementById('mermaidWrapper');
    if (!wrapper) return;

    if (action === 'in') {
        currentGraphZoom = Math.min(currentGraphZoom + 0.2, 3);
    } else if (action === 'out') {
        currentGraphZoom = Math.max(currentGraphZoom - 0.2, 0.3);
    } else {
        currentGraphZoom = 1;
    }

    wrapper.style.transform = `scale(${currentGraphZoom})`;
    wrapper.style.transformOrigin = 'center top';
}


function downloadGraphSVG() {
    const svg = document.querySelector('#mermaidWrapper svg');
    if (!svg) {
        alert('No graph to download');
        return;
    }

    const svgData = new XMLSerializer().serializeToString(svg);
    const blob = new Blob([svgData], { type: 'image/svg+xml' });
    const url = URL.createObjectURL(blob);

    const a = document.createElement('a');
    a.href = url;
    a.download = 'unfoldai-concept-graph.svg';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
}


// ===============================
//  SECTION SWITCHING
// ===============================
function switchSection(name, navEl) {
    document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
    if (navEl) navEl.classList.add('active');

    document.querySelectorAll('.content-section').forEach(s => s.classList.remove('active'));
    const target = document.getElementById('section-' + name);
    if (target) target.classList.add('active');

    // When switching to graph, re-render if needed
    if (name === 'graph') {
        setTimeout(() => {
            const wrapper = document.getElementById('mermaidWrapper');
            if (wrapper && !wrapper.querySelector('svg')) {
                // SVG not rendered yet, try again
                tryRenderMermaid();
            }
        }, 150);
    }

    // Mobile: close sidebar
    if (window.innerWidth <= 900) {
        document.getElementById('sidebar').classList.remove('open');
    }
}


function toggleSidebar() {
    document.getElementById('sidebar').classList.toggle('open');
}


// ===============================
//  SLIDER
// ===============================
function initSlider() {
    const slider = document.getElementById('maxIterations');
    const display = document.getElementById('iterationValue');
    if (slider && display) {
        slider.addEventListener('input', () => { display.textContent = slider.value; });
    }
}


// ===============================
//  FORM SUBMIT
// ===============================
function initFormSubmit() {
    const form = document.getElementById('queryForm');
    if (!form) return;

    form.addEventListener('submit', (e) => {
        const q = document.getElementById('queryInput').value.trim();
        if (!q) { e.preventDefault(); return; }

        const lo = document.getElementById('loadingOverlay');
        if (lo) { lo.style.display = 'block'; animateLoading(); }

        const btn = document.getElementById('submitBtn');
        if (btn) {
            btn.disabled = true;
            btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Unfolding...';
        }
    });
}


function animateLoading() {
    const steps = ['ls1', 'ls2', 'ls3', 'ls4'];
    let idx = 0;
    setInterval(() => {
        if (idx > 0) {
            const p = document.getElementById(steps[idx - 1]);
            if (p) { p.classList.remove('active'); p.classList.add('done'); }
        }
        if (idx < steps.length) {
            const s = document.getElementById(steps[idx]);
            if (s) s.classList.add('active');
            idx++;
        } else {
            idx = 0;
            steps.forEach(s => {
                const el = document.getElementById(s);
                if (el) el.classList.remove('active', 'done');
            });
        }
    }, 2500);
}


// ===============================
//  PARTICLES
// ===============================
function initParticles() {
    const c = document.getElementById('particleCanvas');
    if (!c) return;
    const ctx = c.getContext('2d');
    let particles = [];

    function resize() { c.width = window.innerWidth; c.height = window.innerHeight; }
    function create() {
        particles = [];
        const count = Math.min(40, Math.floor((c.width * c.height) / 35000));
        for (let i = 0; i < count; i++) {
            particles.push({
                x: Math.random() * c.width,
                y: Math.random() * c.height,
                vx: (Math.random() - 0.5) * 0.2,
                vy: (Math.random() - 0.5) * 0.2,
                r: Math.random() * 1.2 + 0.3,
                a: Math.random() * 0.2 + 0.04
            });
        }
    }
    function draw() {
        ctx.clearRect(0, 0, c.width, c.height);
        particles.forEach(p => {
            p.x += p.vx; p.y += p.vy;
            if (p.x < 0) p.x = c.width;
            if (p.x > c.width) p.x = 0;
            if (p.y < 0) p.y = c.height;
            if (p.y > c.height) p.y = 0;
            ctx.beginPath();
            ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
            ctx.fillStyle = `rgba(99,102,241,${p.a})`;
            ctx.fill();
        });
        for (let i = 0; i < particles.length; i++) {
            for (let j = i + 1; j < particles.length; j++) {
                const dx = particles[i].x - particles[j].x;
                const dy = particles[i].y - particles[j].y;
                const d = Math.sqrt(dx * dx + dy * dy);
                if (d < 100) {
                    ctx.beginPath();
                    ctx.moveTo(particles[i].x, particles[i].y);
                    ctx.lineTo(particles[j].x, particles[j].y);
                    ctx.strokeStyle = `rgba(99,102,241,${0.025 * (1 - d / 100)})`;
                    ctx.lineWidth = 0.5;
                    ctx.stroke();
                }
            }
        }
        requestAnimationFrame(draw);
    }
    resize(); create(); draw();
    window.addEventListener('resize', () => { resize(); create(); });
}


// ============================================
//  RECURSIVE EXPLORATION
// ============================================
function exploreConcept(chipEl) {
    const concept = chipEl.dataset.concept;
    const depth = parseInt(chipEl.dataset.depth) || 1;
    const sessionId = (document.getElementById('sessionId') || {}).value || '';
    const parentAnswer = (document.getElementById('parentAnswer') || {}).value || '';

    if (depth > 3) {
        addExploreMsg("Maximum depth reached!", "warning");
        return;
    }

    // Switch to explore section
    const exploreNav = document.querySelectorAll('.nav-item')[2]; // explore is 3rd nav item
    switchSection('explore', exploreNav);

    // Loading state on chip
    const origHTML = chipEl.innerHTML;
    chipEl.classList.add('loading');
    chipEl.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Unfolding...';

    // Remove empty state
    const empty = document.querySelector('.explore-empty');
    if (empty) empty.remove();

    // Loading indicator in explore body
    const body = document.getElementById('exploreBody');
    const loadId = 'load_' + concept.replace(/\W/g, '_');
    const ld = document.createElement('div');
    ld.className = 'explore-loading';
    ld.id = loadId;
    ld.innerHTML = `<i class="fas fa-circle-notch"></i> Unfolding "${escapeHTML(concept)}" at depth ${depth}...`;
    body.appendChild(ld);

    addBreadcrumb(concept);
    body.scrollIntoView({ behavior: 'smooth', block: 'nearest' });

    fetch('/explore', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ concept, session_id: sessionId, depth, parent_answer: parentAnswer })
    })
    .then(r => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
    })
    .then(data => {
        // Remove loading
        const ldEl = document.getElementById(loadId);
        if (ldEl) ldEl.remove();

        // Restore chip
        chipEl.classList.remove('loading');
        chipEl.innerHTML = origHTML;

        // Render exploration result
        renderExploreNode(data, body);

        // Update mermaid graph with new data
        if (data.updated_mermaid) {
            console.log('Updating graph with new mermaid code');
            renderMermaidCode(data.updated_mermaid);
        }
    })
    .catch(err => {
        console.error('Explore error:', err);
        const ldEl = document.getElementById(loadId);
        if (ldEl) {
            ldEl.className = 'explore-node';
            ldEl.innerHTML = `<div style="color:#f43f5e;display:flex;align-items:center;gap:8px">
                <i class="fas fa-triangle-exclamation"></i>
                Failed to explore: ${escapeHTML(err.message)}
            </div>`;
        }
        chipEl.classList.remove('loading');
        chipEl.innerHTML = origHTML;
    });
}


function renderExploreNode(data, container) {
    const div = document.createElement('div');
    div.className = 'explore-node';

    const dc = `d${Math.min(data.depth || 1, 3)}`;
    const conf = Math.round((data.confidence || 0) * 100);

    let subHTML = '';
    if (data.sub_concepts && data.sub_concepts.length > 0 && !data.at_max_depth) {
        const nextDepth = (data.depth || 1) + 1;
        subHTML = `
            <div class="explore-sub-label"><i class="fas fa-sitemap"></i> Go deeper:</div>
            <div class="concept-chips">
                ${data.sub_concepts.map(sc => {
                    const term = sc.term || sc;
                    const diff = sc.difficulty || 'medium';
                    return `<button class="chip chip-${diff}"
                        data-concept="${escapeHTML(term)}" data-difficulty="${diff}" data-depth="${nextDepth}"
                        onclick="exploreConcept(this)">
                        <span class="chip-dot"></span>
                        <span class="chip-text">${escapeHTML(term)}</span>
                        <i class="fas fa-chevron-right chip-arrow"></i>
                    </button>`;
                }).join('')}
            </div>`;
    }

    div.innerHTML = `
        <div class="explore-node-head">
            <span class="depth-tag ${dc}">Depth ${data.depth || 1}</span>
            <span class="explore-node-title">${escapeHTML(data.concept || '')}</span>
            <span class="explore-node-conf"><i class="fas fa-chart-line"></i> ${conf}%</span>
        </div>
        <div class="explore-node-body">${escapeHTML(data.explanation || '')}</div>
        ${subHTML}
    `;

    container.appendChild(div);
    div.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}


function addBreadcrumb(concept) {
    const trail = document.getElementById('breadcrumbTrail');
    if (!trail) return;

    const sep = document.createElement('span');
    sep.className = 'crumb-sep';
    sep.textContent = '›';
    trail.appendChild(sep);

    const crumb = document.createElement('span');
    crumb.className = 'crumb';
    crumb.textContent = concept.length > 18 ? concept.substring(0, 16) + '…' : concept;
    trail.appendChild(crumb);
}


function addExploreMsg(msg, type) {
    const body = document.getElementById('exploreBody');
    if (!body) return;
    const empty = body.querySelector('.explore-empty');
    if (empty) empty.remove();

    const div = document.createElement('div');
    div.className = 'explore-node';
    const color = type === 'warning' ? '#f59e0b' : '#6366f1';
    const icon = type === 'warning' ? 'triangle-exclamation' : 'circle-info';
    div.innerHTML = `<div style="display:flex;align-items:center;gap:8px;color:${color}">
        <i class="fas fa-${icon}"></i><span>${msg}</span></div>`;
    body.appendChild(div);
}


// ===============================
//  UTILITIES
// ===============================
function copyContent(id) {
    const el = document.getElementById(id);
    if (!el) return;
    navigator.clipboard.writeText(el.innerText || el.textContent).then(() => {
        const sec = el.closest('.content-section');
        const btn = sec ? sec.querySelector('.action-btn') : null;
        if (btn) {
            const o = btn.innerHTML;
            btn.innerHTML = '<i class="fas fa-check"></i> Copied';
            btn.style.color = '#10b981';
            setTimeout(() => { btn.innerHTML = o; btn.style.color = ''; }, 2000);
        }
    });
}


function escapeHTML(s) {
    if (!s) return '';
    const d = document.createElement('div');
    d.textContent = s;
    return d.innerHTML;
}