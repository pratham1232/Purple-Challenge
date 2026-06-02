/**
 * Purplle Store Intelligence — Live Dashboard JS
 */

const STORE_ID = 'STORE_BLR_002';
const REFRESH_INTERVAL = 5000; // 5 seconds

// State
let conversionHistory = Array(10).fill(0);
let isSystemHealthy = true;

// DOM Elements
const els = {
    visitors: document.getElementById('val-visitors'),
    conversion: document.getElementById('val-conversion'),
    queue: document.getElementById('val-queue'),
    abandon: document.getElementById('val-abandon'),
    queueCard: document.getElementById('queue-card'),
    heatmapContainer: document.getElementById('heatmap-container'),
    heatmapConfidence: document.getElementById('heatmap-confidence'),
    anomaliesContainer: document.getElementById('anomalies-container'),
    funnelContainer: document.getElementById('funnel-container'),
    staleBanner: document.getElementById('stale-feed-banner'),
    systemStatus: document.getElementById('system-status'),
    statusDot: document.querySelector('.status-dot'),
    canvas: document.getElementById('conversion-chart')
};

// Main polling loop
async function fetchAllData() {
    try {
        await Promise.all([
            fetchHealth(),
            fetchMetrics(),
            fetchHeatmap(),
            fetchAnomalies(),
            fetchFunnel()
        ]);
    } catch (error) {
        console.error("Error fetching data:", error);
    }
}

async function fetchHealth() {
    try {
        const res = await fetch('/health');
        const data = await res.json();
        
        const storeHealth = data.stores[STORE_ID];
        if (!storeHealth) return;

        if (storeHealth.feed_status === 'STALE_FEED') {
            els.staleBanner.classList.remove('hidden');
            els.systemStatus.textContent = 'Stale Feed';
            els.statusDot.className = 'status-dot error';
            isSystemHealthy = false;
        } else {
            els.staleBanner.classList.add('hidden');
            els.systemStatus.textContent = 'Live';
            els.statusDot.className = 'status-dot healthy';
            isSystemHealthy = true;
        }
    } catch (e) {
        els.systemStatus.textContent = 'Disconnected';
        els.statusDot.className = 'status-dot error';
    }
}

async function fetchMetrics() {
    const res = await fetch(`/stores/${STORE_ID}/metrics`);
    if (!res.ok) return;
    const data = await res.json();

    els.visitors.textContent = data.unique_visitors.toLocaleString();
    
    const convPct = (data.conversion_rate * 100).toFixed(1);
    els.conversion.textContent = `${convPct}%`;
    
    // Update sparkline data
    conversionHistory.shift();
    conversionHistory.push(data.conversion_rate);
    drawSparkline();

    // Queue depth logic
    const qd = data.current_queue_depth;
    els.queue.textContent = qd;
    
    els.queueCard.className = 'card metric-card queue-card';
    if (qd < 3) els.queueCard.classList.add('level-green');
    else if (qd <= 6) els.queueCard.classList.add('level-yellow');
    else els.queueCard.classList.add('level-red');

    // Abandonment
    const abndPct = (data.abandonment_rate * 100).toFixed(1);
    els.abandon.textContent = `${abndPct}%`;
}

async function fetchHeatmap() {
    const res = await fetch(`/stores/${STORE_ID}/heatmap`);
    if (!res.ok) return;
    const data = await res.json();

    els.heatmapConfidence.textContent = `${data.data_confidence} CONFIDENCE`;
    els.heatmapConfidence.className = `badge ${data.data_confidence}`;

    els.heatmapContainer.innerHTML = data.zones.map(z => `
        <div class="zone-item">
            <div class="zone-header">
                <span class="zone-name">${z.zone_id}</span>
                <span class="zone-freq">${z.visit_frequency} visits</span>
            </div>
            <div class="zone-dwell">
                ${z.avg_dwell_seconds.toFixed(1)}<span>s avg dwell</span>
            </div>
            <div class="zone-bar-bg"></div>
            <div class="zone-bar-fill" style="width: ${z.normalised_score}%"></div>
        </div>
    `).join('');
}

async function fetchAnomalies() {
    const res = await fetch(`/stores/${STORE_ID}/anomalies`);
    if (!res.ok) return;
    const data = await res.json();

    if (data.anomalies.length === 0) {
        els.anomaliesContainer.innerHTML = '<div class="empty-state">No active anomalies detected</div>';
        return;
    }

    els.anomaliesContainer.innerHTML = data.anomalies.map(a => `
        <div class="anomaly-item severity-${a.severity}">
            <div class="anomaly-header">
                <span class="badge ${a.severity}">${a.type}</span>
                <span class="anomaly-time">${new Date(a.detected_at).toLocaleTimeString()}</span>
            </div>
            <div class="anomaly-desc">${a.description}</div>
            <div class="anomaly-action">${a.suggested_action}</div>
        </div>
    `).join('');
}

async function fetchFunnel() {
    const res = await fetch(`/stores/${STORE_ID}/funnel`);
    if (!res.ok) return;
    const data = await res.json();

    els.funnelContainer.innerHTML = data.funnel.map(f => `
        <div class="funnel-stage">
            <div class="funnel-value">${f.sessions}</div>
            <div class="funnel-label">${f.stage.replace('_', ' ')}</div>
            ${f.drop_off_pct > 0 ? `<div class="funnel-drop">-${f.drop_off_pct}%</div>` : ''}
        </div>
    `).join('');
}

function drawSparkline() {
    const ctx = els.canvas.getContext('2d');
    const w = els.canvas.width;
    const h = els.canvas.height;
    
    ctx.clearRect(0, 0, w, h);
    
    // Auto-scale
    const min = Math.min(...conversionHistory) * 0.8;
    const max = Math.max(...conversionHistory, 0.1) * 1.2;
    const range = max - min;
    
    const step = w / (conversionHistory.length - 1);
    
    ctx.beginPath();
    ctx.strokeStyle = '#E91E63';
    ctx.lineWidth = 2;
    ctx.lineJoin = 'round';
    
    conversionHistory.forEach((val, i) => {
        const x = i * step;
        const y = h - ((val - min) / range * h);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
    });
    
    ctx.stroke();
    
    // Gradient fill
    ctx.lineTo(w, h);
    ctx.lineTo(0, h);
    ctx.closePath();
    
    const gradient = ctx.createLinearGradient(0, 0, 0, h);
    gradient.addColorStop(0, 'rgba(233, 30, 99, 0.2)');
    gradient.addColorStop(1, 'rgba(233, 30, 99, 0)');
    
    ctx.fillStyle = gradient;
    ctx.fill();
}

// Initial fetch and start polling
fetchAllData();
setInterval(fetchAllData, REFRESH_INTERVAL);
