/* TrustFlow AI — Enterprise B2B Transaction Intelligence Platform */
/* Session guard: if the login session expires, send the user back to the sign-in page. */
(function () {
  const nativeFetch = window.fetch.bind(window);
  window.fetch = async (...args) => {
    const res = await nativeFetch(...args);
    if (res.status === 401) { window.location.href = '/login'; }
    return res;
  };
})();
const joinMeta = (...parts) => parts.filter(x => x && String(x).trim()).join(' · ');

const PAGE_META = {
  overview: { group: 'Workspace', title: 'Business Overview' },
  transactions: { group: 'Workspace', title: 'Transaction Management' },
  'ai-insights': { group: 'Workspace', title: 'AI Insights' },
  'purchase-orders': { group: 'Procurement & Sales', title: 'Purchase Orders' },
  'sales-orders': { group: 'Procurement & Sales', title: 'Sales Orders' },
  'goods-receipts': { group: 'Procurement & Sales', title: 'Goods Receipts' },
  invoices: { group: 'Procurement & Sales', title: 'Supplier Invoices' },
  reconciliation: { group: 'Financial Management', title: 'Payment Reconciliation' },
  outstanding: { group: 'Financial Management', title: 'Outstanding Payments' },
  'payment-history': { group: 'Financial Management', title: 'Payment History' },
  disputes: { group: 'Resolution Management', title: 'Disputes Investigation' },
  approvals: { group: 'Resolution Management', title: 'Pending Approvals' },
  resolved: { group: 'Resolution Management', title: 'Resolved Cases' },
  vendors: { group: 'Business Management', title: 'Vendors & Customers' },
  reports: { group: 'Business Management', title: 'Reports & Analytics' },
  integrations: { group: 'Administration', title: 'Integrations & Channels' },
  settings: { group: 'Administration', title: 'Account & System Settings' },
};

const I18N = {
  en: {
    nav_workspace: 'Workspace',
    nav_procurement: 'Procurement & Sales',
    nav_financial: 'Financial Management',
    nav_resolution: 'Resolution Management',
    nav_business: 'Business Management',
    nav_admin: 'Administration',
    page_overview: 'Overview',
    page_transactions: 'Transactions',
    page_ai_insights: 'AI Insights',
    page_po: 'Purchase Orders',
    page_so: 'Sales Orders',
    page_grn: 'Goods Receipts',
    page_invoices: 'Invoices',
    page_reconciliation: 'Payment Reconciliation',
    page_outstanding: 'Outstanding Payments',
    page_pay_history: 'Payment History',
    page_disputes: 'Disputes',
    page_approvals: 'Pending Approvals',
    page_resolved: 'Resolved Cases',
    page_vendors: 'Vendors & Customers',
    page_reports: 'Reports & Analytics',
    page_integrations: 'Integrations',
    page_settings: 'Settings',
  },
  ta: {
    nav_workspace: 'பணியிடம்',
    nav_procurement: 'கொள்முதல் & விற்பனை',
    nav_financial: 'நிதி மேலாண்மை',
    nav_resolution: 'தீர்வு மேலாண்மை',
    nav_business: 'வணிக மேலாண்மை',
    nav_admin: 'நிர்வாகம்',
    page_overview: 'வணிக மேலோட்டம்',
    page_transactions: 'பரிவர்த்தனைகள்',
    page_ai_insights: 'AI நுண்ணறிவு',
    page_po: 'கொள்முதல் ஆர்டர்கள்',
    page_so: 'விற்பனை ஆர்டர்கள்',
    page_grn: 'சரக்கு ரசீதுகள் (GRN)',
    page_invoices: 'சப்ளையர் பில்கள்',
    page_reconciliation: 'கட்டண ஒத்திசைவு',
    page_outstanding: 'நிலுவை தொகைகள்',
    page_pay_history: 'கட்டண வரலாறு',
    page_disputes: 'சர்ச்சைகள்',
    page_approvals: 'ஒப்புதல் நிலுவை',
    page_resolved: 'தீர்க்கப்பட்டவை',
    page_vendors: 'சப்ளையர்கள்',
    page_reports: 'அறிக்கைகள் & பகுப்பாய்வு',
    page_integrations: 'ஒருங்கிணைப்புகள்',
    page_settings: 'அமைப்புகள்',
  },
};

const state = {
  page: 'overview',
  uiLang: 'en',
  health: null,
  records: { shop: null, vendors: [], products: [], purchase_orders: [], invoices: [], deliveries: [], payments: [], agreements: [] },
  paySummary: { kpis: {}, invoices: [], transactions: [], unmatched_payments: [], duplicate_alerts: [], uncertain_allocations: [], discrepancies: [] },
  intelSummary: { kpis: {}, severity_counts: {}, attention_groups: [], findings: [], last_scan: null },
  lifecycle: [],
  salesOrders: [],
  vendorIntelCache: {},
  findingFilter: { severity: 'all', status: 'open' },
  disputes: [],
  fixtures: [],
  selectedTxnInvoice: null,
  selectedDisputeId: null,
  selectedVendorId: null,
  txnFilter: { search: '', status: 'all', sortBy: 'invoice_number', sortDir: 'asc', page: 1, pageSize: 8 },
  // Integrations sandbox state
  sandboxVendorId: null,
  sandboxContactId: null,
  sandboxMessages: [],
  // Floating AI Assistant state
  ai: {
    open: false,
    minimized: false,
    expanded: false,
    mode: 'auto',     // 'auto' lets backend identify business vs general intent
    context: null,    // { label, invoice_number, po_number, payment_id, dispute_id, vendor_id }
    messages: [],
    loading: false,
    attachedFile: null,
    attachedSample: '',
  },
};

/* ---------- Utilities ---------- */
function esc(str) {
  return String(str ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

function fmtInr(val) {
  const n = Number(val || 0);
  return '₹' + n.toLocaleString('en-IN', { maximumFractionDigits: 2 });
}

function fmtTime(iso) {
  if (!iso) return '—';
  return String(iso).slice(0, 10);
}

function nowTimeStr() {
  return new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

function refreshIcons() {
  if (window.lucide && typeof window.lucide.createIcons === 'function') {
    window.lucide.createIcons();
  }
}

function statusBadge(st) {
  const s = String(st || '').toUpperCase();
  let cls = '';
  if (['PAID', 'RESOLVED', 'MATCHED', 'RECEIVED', 'COMPLETED', 'SUCCESSFUL', 'ISSUED', 'CONFIRMED', 'CLEAN', 'NONE_NEEDED'].includes(s)) cls = 'ok';
  else if (['PARTIALLY_PAID', 'PENDING', 'AWAITING_APPROVAL', 'AWAITING_CLARIFICATION', 'AWAITING_SHOPKEEPER', 'AWAITING_SUPPLIER', 'UNDER_REVIEW', 'RESOLUTION_PROPOSED', 'PARTIAL', 'UNCERTAIN_PENDING_CONFIRMATION', 'MEDIUM', 'MODIFIED', 'UNCONFIRMED', 'REVIEW_NEEDED', 'AWAITING_INVOICE', 'PENDING_ACTION'].includes(s)) cls = 'warn';
  else if (['UNPAID', 'OVERPAID', 'DISPUTED', 'ON_HOLD', 'REJECTED', 'FAILED', 'REVERSED', 'DAMAGED', 'WRONG_PRODUCT', 'DUPLICATE', 'DUPLICATE_PAYMENT', 'CRITICAL', 'HIGH', 'CRITICAL_RISK', 'ATTENTION_REQUIRED', 'DISCREPANCY', 'VARIANCE', 'MISSING_GRN', 'MISSING_PO'].includes(s)) cls = 'err';
  return `<span class="badge ${cls}">${esc(String(st || 'N/A').replaceAll('_', ' '))}</span>`;
}

function formatSimpleMarkdown(text) {
  let html = esc(text || '');
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/`([^`]+)`/g, '<code style="background:var(--bg-subtle);padding:1px 5px;border-radius:4px;font-size:12px;">$1</code>');
  html = html.replace(/\n/g, '<br>');
  return html;
}

function showTooltip(ev, html) {
  const tt = document.getElementById('chart-tooltip');
  tt.innerHTML = html;
  tt.style.display = 'block';
  tt.style.left = Math.min(window.innerWidth - 220, ev.clientX + 12) + 'px';
  tt.style.top = Math.max(10, ev.clientY - 32) + 'px';
}

function hideTooltip() {
  document.getElementById('chart-tooltip').style.display = 'none';
}

function fileUrlFor(pathStr) {
  if (!pathStr) return '';
  const fname = String(pathStr).split(/[/\\]/).pop();
  const isSample = state.fixtures.some(f => f.filename === fname);
  return isSample ? `/api/sample-file/${encodeURIComponent(fname)}` : `/api/upload-file/${encodeURIComponent(fname)}`;
}

/* ---------- Data Loading ---------- */
async function loadAllData() {
  const [healthRes, recRes, payRes, dispRes, fixRes, intelRes, lifeRes, soRes] = await Promise.all([
    fetch('/api/health').then(r => r.json()).catch(() => null),
    fetch('/api/records').then(r => r.json()).catch(() => ({})),
    fetch('/api/payments/summary').then(r => r.json()).catch(() => ({})),
    fetch('/api/disputes').then(r => r.json()).catch(() => ({ disputes: [] })),
    fetch('/api/fixtures').then(r => r.json()).catch(() => ({ fixtures: [] })),
    fetch('/api/intelligence/summary').then(r => r.json()).catch(() => null),
    fetch('/api/intelligence/lifecycle').then(r => r.json()).catch(() => ({ transactions: [] })),
    fetch('/api/sales-orders').then(r => r.json()).catch(() => ({ sales_orders: [] })),
  ]);

  if (healthRes) state.health = healthRes;
  state.records = recRes || state.records;
  state.paySummary = payRes || state.paySummary;
  state.disputes = (dispRes && dispRes.disputes) || [];
  state.fixtures = (fixRes && fixRes.fixtures) || [];
  if (intelRes) state.intelSummary = intelRes;
  state.lifecycle = (lifeRes && lifeRes.transactions) || [];
  state.salesOrders = (soRes && soRes.sales_orders) || [];
  state.vendorIntelCache = {};

  // Default selections
  const vendors = state.records.vendors || [];
  if (!state.selectedVendorId && vendors.length) state.selectedVendorId = vendors[0].id;
  if (!state.sandboxVendorId && vendors.length) {
    state.sandboxVendorId = vendors[0].id;
    state.sandboxContactId = vendors[0].contacts && vendors[0].contacts[0] ? vendors[0].contacts[0].id : null;
  }
  const invs = buildUnifiedTransactions();
  if (!state.selectedTxnInvoice && invs.length) state.selectedTxnInvoice = invs[0].invoice_number;
  if (!state.selectedDisputeId && state.disputes.length) state.selectedDisputeId = state.disputes[0].id;

  updateChromeMetadata();
  populateAiSampleSelect();
  renderCurrentPage();
}

function updateChromeMetadata() {
  const shop = state.records.shop;
  if (shop) {
    document.getElementById('user-name').textContent = shop.owner_name || 'Shopkeeper';
    document.getElementById('user-shop').textContent = shop.shop_name || 'Business';
    document.getElementById('user-avatar').textContent = (shop.owner_name || 'S').charAt(0).toUpperCase();
    document.getElementById('brand-shop-sub').textContent = joinMeta(shop.shop_name, shop.city) || 'B2B Suite';
  }

  const openDisputes = state.disputes.filter(d => d.status !== 'RESOLVED');
  const pendingApprovals = state.disputes.filter(d => ['AWAITING_APPROVAL', 'ON_HOLD', 'AWAITING_CLARIFICATION', 'AWAITING_SHOPKEEPER', 'RESOLUTION_PROPOSED'].includes(d.status));
  const openFindingsCount = (state.intelSummary.findings || []).length;
  const urgentFindings = (state.intelSummary.findings || []).filter(f => f.severity === 'Critical' || f.severity === 'High').length;
  const totalAlerts = urgentFindings || pendingApprovals.length;

  document.getElementById('badge-disputes').textContent = openDisputes.length;
  document.getElementById('badge-approvals').textContent = pendingApprovals.length + (state.paySummary.uncertain_allocations || []).length;
  document.getElementById('badge-insights').textContent = openFindingsCount;

  const notifDot = document.getElementById('notif-count');
  const aiBadge = document.getElementById('ai-launcher-badge');
  if (totalAlerts > 0) {
    notifDot.style.display = 'flex';
    notifDot.textContent = totalAlerts;
    aiBadge.style.display = 'inline-flex';
    aiBadge.textContent = totalAlerts;
  } else {
    notifDot.style.display = 'none';
    aiBadge.style.display = 'none';
  }

  const alerts = [];
  pendingApprovals.forEach(d => alerts.push({
    title: `${d.id} · ${d.invoice_number || d.vendor_name}`,
    sub: `${String(d.category).replaceAll('_', ' ')} (${d.status})`,
    onclick: `openDisputeDetail('${d.id}'); closePopovers();`,
  }));
  (state.paySummary.uncertain_allocations || []).forEach(u => alerts.push({
    title: `Uncertain Match: ${u.payment_id} → ${u.invoice_number}`,
    sub: `${fmtInr(u.allocated_amount_inr)} awaiting human confirmation`,
    onclick: `navigate('reconciliation'); closePopovers();`,
  }));
  (state.paySummary.duplicate_alerts || []).forEach(da => alerts.push({
    title: `Duplicate Alert: ${da.invoice_number || da.payment_id}`,
    sub: `${fmtInr(da.amount_inr)} (${da.utr_reference})`,
    onclick: `navigate('reconciliation'); closePopovers();`,
  }));

  document.getElementById('notif-list').innerHTML = alerts.length
    ? alerts.map(a => `<div class="popover-item" onclick="${a.onclick}"><strong>${esc(a.title)}</strong><div style="color:var(--text-muted);font-size:11.5px;margin-top:2px;">${esc(a.sub)}</div></div>`).join('')
    : '<div class="popover-item" style="color:var(--text-muted);">No pending alerts. All active workflows are clear.</div>';

  if (state.health && state.health.sie) {
    document.getElementById('sidebar-engine-status').textContent = state.health.sie.reachable
      ? 'SIE Connected · LangGraph'
      : 'Local Engine · LangGraph';
  }
}

function buildUnifiedTransactions() {
  const vendorsById = Object.fromEntries((state.records.vendors || []).map(v => [v.id, v]));
  const posByNum = Object.fromEntries((state.records.purchase_orders || []).map(p => [p.po_number, p]));
  const delivsByInv = {};
  (state.records.deliveries || []).forEach(d => {
    if (!delivsByInv[d.invoice_number]) delivsByInv[d.invoice_number] = [];
    delivsByInv[d.invoice_number].push(d);
  });
  const payInvMap = Object.fromEntries((state.paySummary.invoices || []).map(i => [i.invoice_number, i]));
  const dispByInv = {};
  state.disputes.forEach(d => {
    if (d.invoice_number) {
      if (!dispByInv[d.invoice_number]) dispByInv[d.invoice_number] = [];
      dispByInv[d.invoice_number].push(d);
    }
  });

  return (state.records.invoices || []).map((inv, idx) => {
    const po = posByNum[inv.po_number] || null;
    const vendor = vendorsById[inv.vendor_id] || null;
    const delivs = delivsByInv[inv.invoice_number] || [];
    const pInfo = payInvMap[inv.invoice_number] || {};
    const disps = dispByInv[inv.invoice_number] || [];
    const deliveredQty = delivs.reduce((acc, d) => acc + Number(d.delivered_qty || 0), 0);
    const hasOpenDispute = disps.some(d => d.status !== 'RESOLVED');
    let reconStatus = 'Matched';
    if (hasOpenDispute) reconStatus = 'Disputed';
    else if (!delivs.length) reconStatus = 'Pending GRN';
    else if (po && (Number(po.ordered_qty) !== Number(inv.invoiced_qty) || Math.abs(Number(po.total_amount_inr) - Number(inv.total_amount_inr)) > 1)) reconStatus = 'Variance';
    else if (delivs.some(d => ['damaged', 'partial', 'wrong_product'].includes(String(d.condition).toLowerCase())) || (po && deliveredQty < Number(po.ordered_qty))) reconStatus = 'GRN Mismatch';

    return {
      txn_id: `TXN-${1001 + idx}`,
      invoice_number: inv.invoice_number,
      po_number: inv.po_number || '—',
      so_number: null, // Not synced in current procurement DB schema
      vendor_id: inv.vendor_id,
      vendor_name: vendor ? vendor.name : inv.vendor_id,
      product_name: inv.raw_product_name,
      invoiced_qty: inv.invoiced_qty,
      ordered_qty: po ? po.ordered_qty : null,
      delivered_qty: delivs.length ? deliveredQty : null,
      amount_inr: inv.total_amount_inr,
      paid_inr: pInfo.successful_paid_inr ?? 0,
      outstanding_inr: pInfo.outstanding_inr ?? inv.total_amount_inr,
      reconciliation_status: reconStatus,
      grn_status: pInfo.grn_status || (delivs[0] ? delivs[0].condition : 'pending'),
      payment_status: pInfo.payment_status || 'UNPAID',
      date: (disps[0] && disps[0].created_at) ? fmtTime(disps[0].created_at) : 'Current Cycle',
      po,
      invoice: inv,
      deliveries: delivs,
      payInfo: pInfo,
      disputes: disps,
    };
  });
}

/* ---------- Navigation & Shell Controls ---------- */
function navigate(page, opts = {}) {
  state.page = page;
  document.querySelectorAll('#sidebar-nav .nav-item').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.page === page);
  });
  const meta = PAGE_META[page] || { group: 'Workspace', title: page };
  const langDict = I18N[state.uiLang] || I18N.en;
  document.getElementById('topbar-group').textContent = meta.group;
  document.getElementById('topbar-title').textContent = langDict[`page_${page.replaceAll('-', '_')}`] || meta.title;
  document.getElementById('app-shell').classList.remove('mobile-nav-open');

  if (opts.invoice_number) state.selectedTxnInvoice = opts.invoice_number;
  if (opts.dispute_id) state.selectedDisputeId = opts.dispute_id;
  if (opts.vendor_id) state.selectedVendorId = opts.vendor_id;

  // Update AI context automatically when navigating to detail views
  if (page === 'transactions' && state.selectedTxnInvoice) {
    const txn = buildUnifiedTransactions().find(t => t.invoice_number === state.selectedTxnInvoice);
    if (txn) setAiContext({ label: `Invoice ${txn.invoice_number} · ${txn.po_number}`, invoice_number: txn.invoice_number, po_number: txn.po_number, vendor_id: txn.vendor_id });
  } else if ((page === 'disputes' || page === 'approvals') && state.selectedDisputeId) {
    const disp = state.disputes.find(d => d.id === state.selectedDisputeId);
    if (disp) setAiContext({ label: `Dispute ${disp.id}${disp.invoice_number ? ' · ' + disp.invoice_number : ''}`, dispute_id: disp.id, invoice_number: disp.invoice_number, po_number: disp.po_number, vendor_id: disp.vendor_id });
  } else if (page === 'vendors' && state.selectedVendorId) {
    const v = (state.records.vendors || []).find(x => x.id === state.selectedVendorId);
    if (v) setAiContext({ label: `Vendor ${v.name}`, vendor_id: v.id });
  } else if (page === 'reconciliation' || page === 'outstanding' || page === 'payment-history') {
    if (opts.invoice_number) {
      setAiContext({ label: `Invoice ${opts.invoice_number}`, invoice_number: opts.invoice_number });
    }
  }

  renderCurrentPage();
}

function toggleSidebar() {
  document.getElementById('app-shell').classList.toggle('sidebar-collapsed');
}

function toggleMobileSidebar() {
  document.getElementById('app-shell').classList.toggle('mobile-nav-open');
}

function setUiLang(lang) {
  state.uiLang = lang;
  document.getElementById('lang-en-btn').classList.toggle('active', lang === 'en');
  document.getElementById('lang-ta-btn').classList.toggle('active', lang === 'ta');
  const dict = I18N[lang] || I18N.en;
  document.querySelectorAll('[data-i18n]').forEach(el => {
    const key = el.getAttribute('data-i18n');
    if (dict[key]) el.textContent = dict[key];
  });
  renderCurrentPage();
}

function toggleNotifPopover() {
  const pop = document.getElementById('notif-popover');
  pop.style.display = pop.style.display === 'block' ? 'none' : 'block';
}

function closePopovers() {
  document.getElementById('notif-popover').style.display = 'none';
  document.getElementById('search-dropdown').style.display = 'none';
}

document.addEventListener('click', (e) => {
  if (!e.target.closest('.notif-wrapper')) document.getElementById('notif-popover').style.display = 'none';
  if (!e.target.closest('.topbar-search')) document.getElementById('search-dropdown').style.display = 'none';
});

/* ---------- Global Search ---------- */
document.getElementById('global-search').addEventListener('input', (e) => {
  const q = e.target.value.trim().toLowerCase();
  const dd = document.getElementById('search-dropdown');
  if (!q) { dd.style.display = 'none'; return; }

  const results = [];
  buildUnifiedTransactions().forEach(t => {
    if (`${t.invoice_number} ${t.po_number} ${t.vendor_name} ${t.product_name}`.toLowerCase().includes(q)) {
      results.push({ type: 'Transaction', title: `${t.invoice_number} · ${t.po_number}`, sub: `${t.vendor_name} · ${fmtInr(t.amount_inr)}`, action: `openTransaction('${t.invoice_number}')` });
    }
  });
  (state.records.vendors || []).forEach(v => {
    if (`${v.name} ${v.category} ${v.city}`.toLowerCase().includes(q)) {
      results.push({ type: 'Vendor', title: v.name, sub: joinMeta(v.category, v.city), action: `openVendor('${v.id}')` });
    }
  });
  state.disputes.forEach(d => {
    if (`${d.id} ${d.invoice_number || ''} ${d.category} ${d.vendor_name || ''}`.toLowerCase().includes(q)) {
      results.push({ type: 'Dispute', title: `${d.id} (${d.status})`, sub: `${d.vendor_name || ''} · ${d.invoice_number || ''}`, action: `openDisputeDetail('${d.id}')` });
    }
  });
  (state.paySummary.transactions || []).forEach(p => {
    if (`${p.payment_id} ${p.utr_reference} ${p.vendor_name || ''}`.toLowerCase().includes(q)) {
      results.push({ type: 'Payment', title: `${p.payment_id} · ${p.utr_reference}`, sub: `${fmtInr(p.amount_inr)} (${p.status})`, action: `navigate('payment-history'); setAiContext({label:'Payment ${p.payment_id}', payment_id:'${p.payment_id}'})` });
    }
  });

  dd.innerHTML = results.length
    ? results.slice(0, 10).map(r => `
        <div class="search-result-item" onclick="${r.action}; closePopovers();">
          <div><strong>${esc(r.title)}</strong><div style="font-size:11.5px;color:var(--text-muted);">${esc(r.sub)}</div></div>
          <span class="badge">${esc(r.type)}</span>
        </div>`).join('')
    : '<div class="search-result-item" style="color:var(--text-muted);">No matching records found.</div>';
  dd.style.display = 'block';
});

/* ---------- Quick Cross-Page Navigation Helpers ---------- */
function openTransaction(invoiceNumber) {
  navigate('transactions', { invoice_number: invoiceNumber });
}
function openDisputeDetail(disputeId) {
  navigate('disputes', { dispute_id: disputeId });
}
function openVendor(vendorId) {
  navigate('vendors', { vendor_id: vendorId });
}

/* ---------- Page Dispatcher ---------- */
function renderCurrentPage() {
  const host = document.getElementById('page-body');
  const p = state.page;
  if (p === 'overview') renderOverview(host);
  else if (p === 'transactions') renderTransactionsPage(host);
  else if (p === 'ai-insights') renderAiInsightsPage(host);
  else if (p === 'purchase-orders') renderPurchaseOrdersPage(host);
  else if (p === 'sales-orders') renderSalesOrdersPage(host);
  else if (p === 'goods-receipts') renderGoodsReceiptsPage(host);
  else if (p === 'invoices') renderInvoicesPage(host);
  else if (p === 'reconciliation') renderReconciliationPage(host);
  else if (p === 'outstanding') renderOutstandingPage(host);
  else if (p === 'payment-history') renderPaymentHistoryPage(host);
  else if (p === 'disputes') renderDisputesPage(host, 'all');
  else if (p === 'approvals') renderDisputesPage(host, 'pending');
  else if (p === 'resolved') renderDisputesPage(host, 'resolved');
  else if (p === 'vendors') renderVendorsPage(host);
  else if (p === 'reports') renderReportsPage(host);
  else if (p === 'integrations') renderIntegrationsPage(host);
  else if (p === 'settings') renderSettingsPage(host);
  refreshIcons();
}

/* ---------- 1. Overview Dashboard ---------- */
function renderOverview(host) {
  const txns = buildUnifiedTransactions();
  const k = state.paySummary.kpis || {};
  const ik = state.intelSummary.kpis || {};
  const sevs = state.intelSummary.severity_counts || { Critical: 0, High: 0, Medium: 0, Low: 0 };
  const findings = state.intelSummary.findings || [];
  const groups = state.intelSummary.attention_groups || [];
  const lastScan = state.intelSummary.last_scan;
  const totalPurchaseVal = ik.total_purchases_inr ?? (state.records.purchase_orders || []).reduce((s, p) => s + Number(p.total_amount_inr || 0), 0);

  // Vendor outstanding chart data
  const vendorOut = {};
  (state.paySummary.invoices || []).forEach(inv => {
    const name = inv.vendor_name || inv.vendor_id || 'Unknown';
    vendorOut[name] = (vendorOut[name] || 0) + Math.max(0, Number(inv.outstanding_inr || 0));
  });
  const maxVendorOut = Math.max(1, ...Object.values(vendorOut));

  // Finding category distribution
  const catCounts = {};
  findings.forEach(f => {
    catCounts[f.category] = (catCounts[f.category] || 0) + 1;
  });

  // Activity bar chart SVG across invoices (ordered / billed vs paid)
  const chartItems = txns.slice(0, 7);
  const maxAmt = Math.max(500, ...chartItems.map(t => Math.max(t.amount_inr || 0, t.paid_inr || 0)));

  host.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Proactive Business Overview</h1>
        <p>Automated transaction monitoring: what needs attention today, financial exposure, and recommended actions.</p>
      </div>
      <div class="header-actions">
        <button class="btn btn-secondary" onclick="runProactiveScanNow()"><i data-lucide="radar" width="15" height="15"></i> Run Intelligence Scan</button>
        <button class="btn btn-secondary" onclick="openNewPoModal()"><i data-lucide="plus" width="15" height="15"></i> New PO &amp; Invoice</button>
        <button class="btn btn-ai" onclick="openAiPanel()"><i data-lucide="sparkles" width="15" height="15"></i> Ask AI Copilot</button>
      </div>
    </div>

    ${lastScan ? `
      <div class="callout ${findings.length ? 'ai' : 'ok'}" style="margin-bottom:16px;justify-content:space-between;align-items:center;flex-wrap:wrap;">
        <div>
          <strong>Proactive Intelligence Active</strong> · Last scan (${esc(lastScan.trigger)}) ${esc(fmtTime(lastScan.completed_at))} —
          <strong>${ik.open_findings ?? findings.length}</strong> open finding(s) across <strong>${ik.transactions_requiring_attention ?? 0}</strong> transaction(s)
          (${sevs.Critical || 0} Critical, ${sevs.High || 0} High, ${sevs.Medium || 0} Medium).
        </div>
        <button class="btn btn-secondary btn-sm" onclick="navigate('ai-insights')">Explore All Findings</button>
      </div>
    ` : ''}

    <div class="kpi-grid">
      <div class="kpi-card" onclick="navigate('purchase-orders')">
        <div class="kpi-top"><span>Total Purchases</span><i data-lucide="clipboard-list" width="15" height="15"></i></div>
        <div class="kpi-val tnum">${fmtInr(totalPurchaseVal)}</div>
        <div class="kpi-sub">${(state.records.purchase_orders || []).length} POs · ${(state.salesOrders || []).length} SO confirmations</div>
      </div>
      <div class="kpi-card" onclick="navigate('invoices')">
        <div class="kpi-top"><span>Total Invoiced</span><i data-lucide="file-text" width="15" height="15"></i></div>
        <div class="kpi-val tnum">${fmtInr(k.total_invoiced_inr || 0)}</div>
        <div class="kpi-sub">${txns.length} invoices tracked</div>
      </div>
      <div class="kpi-card" onclick="navigate('payment-history')">
        <div class="kpi-top"><span>Total Paid (Verified)</span><i data-lucide="check-circle" width="15" height="15"></i></div>
        <div class="kpi-val tnum" style="color:var(--ok);">${fmtInr(k.total_paid_inr || 0)}</div>
        <div class="kpi-sub">${k.fully_paid_invoices || 0} invoices settled</div>
      </div>
      <div class="kpi-card" onclick="navigate('outstanding')">
        <div class="kpi-top"><span>Total Outstanding</span><i data-lucide="wallet" width="15" height="15"></i></div>
        <div class="kpi-val tnum" style="color:var(--warn);">${fmtInr(k.total_outstanding_inr || 0)}</div>
        <div class="kpi-sub">${(k.partially_paid_invoices || 0) + (k.unpaid_invoices || 0)} unpaid / partial</div>
      </div>
      <div class="kpi-card" onclick="navigate('ai-insights')">
        <div class="kpi-top"><span>Transactions Needing Attention</span><i data-lucide="alert-octagon" width="15" height="15"></i></div>
        <div class="kpi-val tnum" style="color:var(--err);">${ik.transactions_requiring_attention ?? 0}</div>
        <div class="kpi-sub">${findings.length} prioritized finding(s)</div>
      </div>
      <div class="kpi-card" onclick="navigate('disputes')">
        <div class="kpi-top"><span>Open Disputes / Unallocated</span><i data-lucide="shield-alert" width="15" height="15"></i></div>
        <div class="kpi-val tnum">${ik.open_disputes ?? 0} / ${ik.unallocated_payments ?? 0}</div>
        <div class="kpi-sub">Disputes / unallocated payments</div>
      </div>
    </div>

    <!-- Proactive Attention-Required Section -->
    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">What Needs My Attention Today</div>
          <div class="card-sub">Independently detected discrepancies, risks, overdue balances, and unconfirmed orders ranked by business impact</div>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <span class="badge err">Critical: ${sevs.Critical || 0}</span>
          <span class="badge err">High: ${sevs.High || 0}</span>
          <span class="badge warn">Medium: ${sevs.Medium || 0}</span>
          <span class="badge">Low: ${sevs.Low || 0}</span>
        </div>
      </div>
      ${groups.length ? `
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px;">
          ${groups.map(g => `
            <button type="button" class="btn btn-secondary btn-sm" onclick="state.findingFilter.category='${esc(g.category)}'; navigate('ai-insights');">
              ${statusBadge(g.severity)}
              <span><strong>${g.count}</strong> ${esc(g.category.replaceAll('_', ' '))} (${fmtInr(g.total_impact_inr)})</span>
            </button>
          `).join('')}
        </div>
      ` : ''}
      ${findings.length ? `
        <div class="table-wrap">
          <table>
            <thead><tr><th>Severity</th><th>Finding</th><th>Expected vs Actual</th><th>Impact</th><th>Confidence</th><th>Recommended Action</th><th>Actions</th></tr></thead>
            <tbody>
              ${findings.slice(0, 8).map(f => `
                <tr>
                  <td>${statusBadge(f.severity)}</td>
                  <td>
                    <strong>${esc(f.title)}</strong>
                    <div style="font-size:11.5px;color:var(--text-muted);">${esc(f.vendor_name || '')} ${f.invoice_number ? `· ${esc(f.invoice_number)}` : ''} ${f.po_number ? `· ${esc(f.po_number)}` : ''}</div>
                  </td>
                  <td style="font-size:12px;"><div>Exp: ${esc(f.expected_value || '—')}</div><div>Act: <strong>${esc(f.actual_value || '—')}</strong></div></td>
                  <td class="tnum"><strong>${fmtInr(f.financial_impact_inr)}</strong></td>
                  <td>${statusBadge(f.confidence_status)}</td>
                  <td style="max-width:230px;font-size:12px;color:var(--text-secondary);">${esc(f.recommended_action)}</td>
                  <td style="white-space:nowrap;">
                    ${f.invoice_number ? `<button class="btn btn-secondary btn-sm" onclick="openTransaction('${esc(f.invoice_number)}')">Inspect</button>` : ''}
                    ${f.dispute_id
                      ? `<button class="btn btn-primary btn-sm" onclick="openDisputeDetail('${esc(f.dispute_id)}')">Dispute</button>`
                      : `<button class="btn btn-primary btn-sm" onclick="promoteFindingToDispute('${esc(f.id)}')">Create Dispute</button>`}
                    <button class="btn btn-ai btn-sm" onclick="askAiWithContext({label:'${esc(f.invoice_number || f.po_number || f.id)}', invoice_number:'${esc(f.invoice_number || '')}', po_number:'${esc(f.po_number || '')}', vendor_id:'${esc(f.vendor_id || '')}'}, 'Why was ${esc(f.invoice_number || f.po_number || f.id)} flagged (${esc(f.category)}) and what should I do?')">Explain</button>
                  </td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      ` : '<div style="color:var(--ok);font-weight:600;padding:12px;">All monitored transactions are currently reconciled cleanly.</div>'}
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <div><div class="card-title">Purchases vs. Verified Payments</div><div class="card-sub">Compare billed invoice amounts against confirmed settlements</div></div>
        </div>
        <div class="chart-box">
          <svg viewBox="0 0 540 210" style="width:100%; height:210px; display:block;">
            ${chartItems.map((t, i) => {
              const x = 34 + i * 72;
              const hInv = Math.max(4, Math.round((t.amount_inr / maxAmt) * 140));
              const hPaid = Math.max(2, Math.round((t.paid_inr / maxAmt) * 140));
              return `
                <rect x="${x}" y="${165 - hInv}" width="20" height="${hInv}" rx="3" fill="#2563eb"
                  onmousemove="showTooltip(event, '<b>${esc(t.invoice_number)}</b><br>Invoiced: ${fmtInr(t.amount_inr)}')" onmouseleave="hideTooltip()"
                  style="cursor:pointer;" onclick="openTransaction('${esc(t.invoice_number)}')"></rect>
                <rect x="${x + 23}" y="${165 - hPaid}" width="20" height="${hPaid}" rx="3" fill="#10b981"
                  onmousemove="showTooltip(event, '<b>${esc(t.invoice_number)}</b><br>Paid: ${fmtInr(t.paid_inr)}')" onmouseleave="hideTooltip()"
                  style="cursor:pointer;" onclick="openTransaction('${esc(t.invoice_number)}')"></rect>
                <text x="${x + 21}" y="185" text-anchor="middle" font-size="10.5" fill="#64748b">${esc(t.invoice_number.replace('INV-', '#'))}</text>
              `;
            }).join('')}
            <line x1="20" y1="165" x2="525" y2="165" stroke="#e2e8f0" />
          </svg>
          <div style="display:flex; gap:16px; font-size:11.5px; color:var(--text-muted); margin-top:4px;">
            <span><span style="display:inline-block;width:10px;height:10px;background:#2563eb;border-radius:2px;margin-right:5px;"></span>Invoiced</span>
            <span><span style="display:inline-block;width:10px;height:10px;background:#10b981;border-radius:2px;margin-right:5px;"></span>Confirmed Paid</span>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div><div class="card-title">Payment Reconciliation Status</div><div class="card-sub">Current invoice settlement distribution</div></div>
          <button class="btn btn-secondary btn-sm" onclick="navigate('reconciliation')">Reconcile</button>
        </div>
        ${renderPaymentStatusChart(k)}
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <div><div class="card-title">Supplier-Wise Outstanding Balances</div><div class="card-sub">Open payable exposure across distributors</div></div>
        </div>
        ${Object.keys(vendorOut).length ? Object.entries(vendorOut).map(([name, val]) => `
          <div class="bar-row">
            <span class="bar-label" title="${esc(name)}">${esc(name)}</span>
            <div class="bar-track"><div class="bar-fill" style="width:${Math.round((val / maxVendorOut) * 100)}%; background:${val > 0 ? '#d97706' : '#059669'};"></div></div>
            <span class="bar-val tnum">${fmtInr(val)}</span>
          </div>
        `).join('') : '<div style="color:var(--text-muted);">No invoice data available.</div>'}
      </div>

      <div class="card">
        <div class="card-header">
          <div><div class="card-title">Dispute Category Distribution</div><div class="card-sub">Breakdown of identified supply chain &amp; billing issues</div></div>
        </div>
        ${Object.keys(catCounts).length ? Object.entries(catCounts).map(([cat, count]) => {
          const pct = Math.round((count / Math.max(1, state.disputes.length)) * 100);
          return `
            <div class="bar-row">
              <span class="bar-label">${esc(cat.replaceAll('_', ' '))}</span>
              <div class="bar-track"><div class="bar-fill" style="width:${pct}%; background:#4f46e5;"></div></div>
              <span class="bar-val tnum">${count} (${pct}%)</span>
            </div>
          `;
        }).join('') : '<div style="color:var(--text-muted);">No disputes recorded yet. Open or report a discrepancy from any transaction or the AI Copilot.</div>'}
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <div class="card-title">Recent Transactions</div>
          <button class="btn btn-secondary btn-sm" onclick="navigate('transactions')">View All</button>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Invoice</th><th>Vendor</th><th>Amount</th><th>Reconciliation</th><th>Payment</th></tr></thead>
            <tbody>
              ${txns.slice(0, 6).map(t => `
                <tr class="clickable" onclick="openTransaction('${esc(t.invoice_number)}')">
                  <td><strong class="tnum">${esc(t.invoice_number)}</strong><div style="font-size:11px;color:var(--text-muted);">${esc(t.po_number)}</div></td>
                  <td>${esc(t.vendor_name)}</td>
                  <td class="tnum">${fmtInr(t.amount_inr)}</td>
                  <td>${statusBadge(t.reconciliation_status)}</td>
                  <td>${statusBadge(t.payment_status)}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title">Pending Approvals &amp; Detected Discrepancies</div>
          <button class="btn btn-secondary btn-sm" onclick="navigate('approvals')">Review Queue</button>
        </div>
        ${renderOverviewAlertsList()}
      </div>
    </div>
  `;
}

function renderPaymentStatusChart(k) {
  const rows = [
    { label: 'Fully Paid', count: k.fully_paid_invoices || 0, color: '#059669' },
    { label: 'Partially Paid', count: k.partially_paid_invoices || 0, color: '#d97706' },
    { label: 'Unpaid', count: k.unpaid_invoices || 0, color: '#dc2626' },
    { label: 'Overpaid', count: k.overpaid_invoices || 0, color: '#4f46e5' },
  ];
  const total = Math.max(1, rows.reduce((s, r) => s + r.count, 0));
  return `
    <div style="display:flex; height:16px; border-radius:999px; overflow:hidden; background:var(--bg-subtle); margin-bottom:16px;">
      ${rows.map(r => r.count ? `<div style="width:${(r.count / total) * 100}%; background:${r.color};" onmousemove="showTooltip(event,'${r.label}: ${r.count} invoices')" onmouseleave="hideTooltip()"></div>` : '').join('')}
    </div>
    <div class="grid-2" style="gap:10px; margin-bottom:0;">
      ${rows.map(r => `
        <div style="border:1px solid var(--border); border-radius:8px; padding:10px; display:flex; justify-content:space-between; align-items:center;">
          <span style="display:flex;align-items:center;gap:7px;font-size:12.5px;"><span style="width:9px;height:9px;border-radius:999px;background:${r.color};"></span>${r.label}</span>
          <strong class="tnum">${r.count}</strong>
        </div>
      `).join('')}
    </div>
  `;
}

function renderOverviewAlertsList() {
  const pending = state.disputes.filter(d => d.status !== 'RESOLVED');
  const payDisc = state.paySummary.discrepancies || [];
  if (!pending.length && !payDisc.length) {
    return '<div style="color:var(--text-muted); font-size:12.5px;">No pending approvals or active payment discrepancies detected.</div>';
  }
  return `
    <div style="display:flex; flex-direction:column; gap:8px;">
      ${pending.slice(0, 4).map(d => `
        <div style="border:1px solid var(--border); border-radius:8px; padding:10px; display:flex; justify-content:space-between; align-items:center; gap:8px;">
          <div>
            <strong>${esc(d.id)} · ${esc(d.invoice_number || d.vendor_name)}</strong>
            <div style="font-size:11.5px; color:var(--text-muted);">${esc((d.category || '').replaceAll('_', ' '))} · Impact ${fmtInr((d.findings || {}).financial_impact_inr || 0)}</div>
          </div>
          <div style="display:flex; gap:6px; align-items:center;">
            ${statusBadge(d.status)}
            <button class="btn btn-secondary btn-sm" onclick="openDisputeDetail('${esc(d.id)}')">Inspect</button>
          </div>
        </div>
      `).join('')}
      ${payDisc.slice(0, 3).map(pd => `
        <div style="border:1px solid var(--warn-border); background:var(--warn-bg); border-radius:8px; padding:10px; display:flex; justify-content:space-between; align-items:center; gap:8px;">
          <div>
            <strong>${esc(pd.invoice_number)} · ${esc(String(pd.type).replaceAll('_', ' '))}</strong>
            <div style="font-size:11.5px; color:#78350f;">${esc(pd.reason)}</div>
          </div>
          <button class="btn btn-secondary btn-sm" onclick="navigate('reconciliation')">Resolve</button>
        </div>
      `).join('')}
    </div>
  `;
}

/* ---------- 2. Transactions Workspace ---------- */
function renderTransactionsPage(host) {
  let txns = buildUnifiedTransactions();
  const f = state.txnFilter;
  if (f.search) {
    const q = f.search.toLowerCase();
    txns = txns.filter(t => `${t.txn_id} ${t.invoice_number} ${t.po_number} ${t.vendor_name} ${t.product_name}`.toLowerCase().includes(q));
  }
  if (f.status !== 'all') {
    txns = txns.filter(t => t.reconciliation_status === f.status || t.payment_status === f.status);
  }
  txns.sort((a, b) => {
    const va = a[f.sortBy] ?? '';
    const vb = b[f.sortBy] ?? '';
    const cmp = typeof va === 'number' ? va - vb : String(va).localeCompare(String(vb));
    return f.sortDir === 'asc' ? cmp : -cmp;
  });

  const totalPages = Math.max(1, Math.ceil(txns.length / f.pageSize));
  if (f.page > totalPages) f.page = totalPages;
  const pageRows = txns.slice((f.page - 1) * f.pageSize, f.page * f.pageSize);
  const selected = buildUnifiedTransactions().find(t => t.invoice_number === state.selectedTxnInvoice) || pageRows[0] || null;

  host.innerHTML = `
    <div class="page-header">
      <div>
        <h1>Transactions</h1>
        <p>Unified three-way procurement lifecycle: Purchase Order &rarr; Goods Receipt &rarr; Supplier Invoice &rarr; Payment.</p>
      </div>
      <div class="header-actions">
        <button class="btn btn-primary" onclick="openNewPoModal()"><i data-lucide="plus" width="15" height="15"></i> Record PO &amp; Invoice</button>
      </div>
    </div>

    <div class="split-layout">
      <div class="card">
        <div class="filter-bar">
          <input type="text" placeholder="Filter TXN, PO, invoice, vendor..." value="${esc(f.search)}" oninput="state.txnFilter.search=this.value; state.txnFilter.page=1; renderCurrentPage();" style="flex:1; min-width:170px;" />
          <select onchange="state.txnFilter.status=this.value; state.txnFilter.page=1; renderCurrentPage();">
            <option value="all" ${f.status === 'all' ? 'selected' : ''}>All Statuses</option>
            <option value="Matched" ${f.status === 'Matched' ? 'selected' : ''}>Matched</option>
            <option value="Variance" ${f.status === 'Variance' ? 'selected' : ''}>Price / Qty Variance</option>
            <option value="Disputed" ${f.status === 'Disputed' ? 'selected' : ''}>Disputed</option>
            <option value="PAID" ${f.status === 'PAID' ? 'selected' : ''}>Paid</option>
            <option value="PARTIALLY_PAID" ${f.status === 'PARTIALLY_PAID' ? 'selected' : ''}>Partially Paid</option>
            <option value="UNPAID" ${f.status === 'UNPAID' ? 'selected' : ''}>Unpaid</option>
          </select>
          <select onchange="state.txnFilter.sortBy=this.value; renderCurrentPage();">
            <option value="invoice_number" ${f.sortBy === 'invoice_number' ? 'selected' : ''}>Sort: Invoice</option>
            <option value="amount_inr" ${f.sortBy === 'amount_inr' ? 'selected' : ''}>Sort: Amount</option>
            <option value="vendor_name" ${f.sortBy === 'vendor_name' ? 'selected' : ''}>Sort: Vendor</option>
          </select>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>TXN ID</th><th>Vendor</th><th>PO / SO</th><th>Invoice</th><th>Amount</th><th>Recon</th><th>Payment</th><th>Date</th>
              </tr>
            </thead>
            <tbody>
              ${pageRows.length ? pageRows.map(t => `
                <tr class="clickable ${selected && selected.invoice_number === t.invoice_number ? 'selected' : ''}"
                    onclick="state.selectedTxnInvoice='${esc(t.invoice_number)}'; setAiContext({label:'Invoice ${esc(t.invoice_number)} · ${esc(t.po_number)}', invoice_number:'${esc(t.invoice_number)}', po_number:'${esc(t.po_number)}', vendor_id:'${esc(t.vendor_id)}'}); renderCurrentPage();">
                  <td class="tnum"><strong>${esc(t.txn_id)}</strong></td>
                  <td>${esc(t.vendor_name)}</td>
                  <td class="tnum">${esc(t.po_number)}<div style="font-size:10.5px;color:var(--text-muted);">SO: ${esc((state.salesOrders.find(s => s.po_number === t.po_number) || {}).so_number || '—')}</div></td>
                  <td class="tnum"><strong>${esc(t.invoice_number)}</strong></td>
                  <td class="tnum">${fmtInr(t.amount_inr)}</td>
                  <td>${statusBadge(t.reconciliation_status)}</td>
                  <td>${statusBadge(t.payment_status)}</td>
                  <td style="color:var(--text-muted);font-size:11.5px;">${esc(t.date)}</td>
                </tr>
              `).join('') : '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:24px;">No matching transactions.</td></tr>'}
            </tbody>
          </table>
        </div>

        <div class="pagination">
          <span>Showing ${pageRows.length} of ${txns.length} transactions</span>
          <div style="display:flex; gap:6px;">
            <button class="btn btn-secondary btn-sm" ${f.page <= 1 ? 'disabled' : ''} onclick="state.txnFilter.page--; renderCurrentPage();">Prev</button>
            <span style="padding:4px 8px;">Page ${f.page} / ${totalPages}</span>
            <button class="btn btn-secondary btn-sm" ${f.page >= totalPages ? 'disabled' : ''} onclick="state.txnFilter.page++; renderCurrentPage();">Next</button>
          </div>
        </div>
      </div>

      <div>
        ${selected ? renderTransactionDetailWorkspace(selected) : '<div class="card">Select a transaction to inspect its complete lifecycle.</div>'}
      </div>
    </div>
  `;
}

function renderTransactionDetailWorkspace(t) {
  const payAllocs = (t.payInfo && t.payInfo.allocations) || [];
  const pdfUrl = t.invoice && t.invoice.pdf_path ? fileUrlFor(t.invoice.pdf_path) : '';
  const lc = state.lifecycle.find(x => x.invoice_number === t.invoice_number) || null;
  const stages = (lc && lc.stages) || {};
  const soInfo = stages.supplier_order || state.salesOrders.find(s => s.po_number === t.po_number) || {};
  const linkedFindings = (state.intelSummary.findings || []).filter(f => f.invoice_number === t.invoice_number || (t.po_number && f.po_number === t.po_number));
  const stageSteps = [
    { key: 'PO', st: (stages.purchase_order || {}).status || (t.po ? 'issued' : 'missing_po') },
    { key: 'SO Confirm', st: soInfo.status || soInfo.confirmation_status || 'missing_so' },
    { key: 'GRN', st: (stages.goods_receipt || {}).status || t.grn_status },
    { key: 'Invoice', st: (stages.invoice || {}).status || t.invoice.status },
    { key: 'Payment', st: (stages.payment || {}).status || t.payment_status },
    { key: 'Recon', st: (stages.reconciliation || {}).status || t.reconciliation_status },
    { key: 'Resolution', st: (stages.resolution || {}).status || 'none_needed' },
  ];

  return `
    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">${esc(t.txn_id)} · ${esc(t.invoice_number)}</div>
          <div class="card-sub">${esc(t.vendor_name)} · ${esc(t.product_name)}</div>
        </div>
        <div style="display:flex; gap:6px;">
          <button class="btn btn-ai btn-sm" onclick="askAiWithContext({label:'Invoice ${esc(t.invoice_number)} · ${esc(t.po_number)}', invoice_number:'${esc(t.invoice_number)}', po_number:'${esc(t.po_number)}', vendor_id:'${esc(t.vendor_id)}'})">
            <i data-lucide="sparkles" width="13" height="13"></i> Ask AI
          </button>
          <button class="btn btn-secondary btn-sm" onclick="openChallengeModal('${esc(t.invoice_number)}', '${esc(t.vendor_id)}')">Challenge / Dispute</button>
        </div>
      </div>

      <div style="margin-bottom:14px;">
        <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:var(--text-muted);margin-bottom:6px;">7-Stage Continuous Lifecycle (Independent Statuses)</div>
        <div style="display:flex;flex-wrap:wrap;gap:6px;">
          ${stageSteps.map(s => `<div style="border:1px solid var(--border);border-radius:6px;padding:5px 8px;background:var(--bg-canvas);font-size:11px;"><div style="color:var(--text-muted);margin-bottom:2px;">${esc(s.key)}</div>${statusBadge(s.st)}</div>`).join('')}
        </div>
      </div>

      <div class="kpi-grid" style="grid-template-columns:repeat(3,1fr); margin-bottom:14px;">
        <div style="border:1px solid var(--border);border-radius:8px;padding:9px;"><div style="font-size:11px;color:var(--text-muted);">Ordered (PO)</div><strong class="tnum">${t.ordered_qty ?? '—'}</strong></div>
        <div style="border:1px solid var(--border);border-radius:8px;padding:9px;"><div style="font-size:11px;color:var(--text-muted);">Invoiced</div><strong class="tnum">${t.invoiced_qty}</strong></div>
        <div style="border:1px solid var(--border);border-radius:8px;padding:9px;"><div style="font-size:11px;color:var(--text-muted);">Delivered (GRN)</div><strong class="tnum">${t.delivered_qty ?? 'Pending'}</strong></div>
      </div>

      <div style="display:flex; flex-direction:column; gap:10px; font-size:12.5px;">
        <div style="border:1px solid var(--border);border-radius:8px;padding:10px;">
          <div style="display:flex;justify-content:space-between;"><strong>1. Purchase Order (${esc(t.po_number)})</strong>${statusBadge(t.po ? 'Confirmed' : 'Unlinked')}</div>
          <div style="color:var(--text-secondary);margin-top:4px;">${t.po ? `${t.po.ordered_qty} units @ ${fmtInr(t.po.total_amount_inr / Math.max(1, t.po.ordered_qty))} = ${fmtInr(t.po.total_amount_inr)}` : 'No linked PO recorded.'}</div>
        </div>

        <div style="border:1px solid var(--border);border-radius:8px;padding:10px;">
          <div style="display:flex;justify-content:space-between;"><strong>2. Supplier Order Confirmation (${esc(soInfo.so_number || 'None')})</strong>${statusBadge(soInfo.status || soInfo.confirmation_status || 'missing_so')}</div>
          <div style="color:var(--text-secondary);margin-top:4px;">${soInfo.so_number ? `Confirmed ${soInfo.confirmed_qty} units @ ${fmtInr(soInfo.confirmed_unit_price_inr)} · ${esc(soInfo.delivery_terms || '')}` : 'No supplier confirmation recorded yet.'}</div>
        </div>

        <div style="border:1px solid var(--border);border-radius:8px;padding:10px;">
          <div style="display:flex;justify-content:space-between;"><strong>3. Goods Receipt (GRN)</strong>${statusBadge(t.grn_status)}</div>
          ${t.deliveries.length ? t.deliveries.map(d => `
            <div style="color:var(--text-secondary);margin-top:4px;">
              ${esc(d.delivery_id)}: ${d.delivered_qty} received (${esc(d.condition)}) · Signed: ${esc(d.signed_by || '—')}
              ${d.notes ? `<div style="color:var(--text-muted);font-size:11.5px;">${esc(d.notes)}</div>` : ''}
            </div>
          `).join('') : '<div style="color:var(--text-muted);margin-top:4px;">No delivery slip / GRN logged yet.</div>'}
        </div>

        <div style="border:1px solid var(--border);border-radius:8px;padding:10px;">
          <div style="display:flex;justify-content:space-between;"><strong>4. Supplier Invoice (${esc(t.invoice_number)})</strong>${statusBadge(t.invoice.status)}</div>
          <div style="color:var(--text-secondary);margin-top:4px;">Billed ${t.invoiced_qty} units · Total ${fmtInr(t.amount_inr)} ${pdfUrl ? `· <a href="${pdfUrl}" target="_blank" style="color:var(--brand);font-weight:600;">Open PDF</a>` : ''}</div>
        </div>

        <div style="border:1px solid var(--border);border-radius:8px;padding:10px;">
          <div style="display:flex;justify-content:space-between;"><strong>5. Payments &amp; Allocations</strong>${statusBadge(t.payment_status)}</div>
          <div style="color:var(--text-secondary);margin-top:4px;">Paid: <strong>${fmtInr(t.paid_inr)}</strong> · Outstanding: <strong>${fmtInr(t.outstanding_inr)}</strong></div>
          ${payAllocs.length ? `<div style="margin-top:6px;">${payAllocs.map(a => `<div style="font-size:11.5px;color:var(--text-muted);">&bull; ${esc(a.payment_id)}: ${fmtInr(a.amount_inr)} (${esc(a.method)} · ${esc(a.utr_reference)}) [${esc(a.allocation_status)}]</div>`).join('')}</div>` : ''}
        </div>

        <div style="border:1px solid var(--border);border-radius:8px;padding:10px;">
          <div style="display:flex;justify-content:space-between;"><strong>6. Proactive Findings &amp; Resolution</strong>${statusBadge(t.reconciliation_status)}</div>
          ${linkedFindings.length ? linkedFindings.map(f => `
            <div style="margin-top:6px;padding:8px;background:var(--bg-canvas);border-radius:6px;border-left:3px solid ${f.severity==='Critical'||f.severity==='High'?'var(--err)':'var(--warn)'};">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                <strong>${esc(f.title)}</strong>${statusBadge(f.severity)}
              </div>
              <div style="color:var(--text-secondary);font-size:12px;margin-top:2px;">${esc(f.description)} · Impact: <strong>${fmtInr(f.financial_impact_inr)}</strong></div>
              <div style="margin-top:5px;display:flex;gap:6px;flex-wrap:wrap;">
                <button class="btn btn-secondary btn-sm" onclick="openFindingHistoryModal('${esc(f.id)}')">History</button>
                <button class="btn btn-secondary btn-sm" onclick="openAddFindingContextModal('${esc(f.id)}')">Add Context / Contradict</button>
                ${f.dispute_id
                  ? `<button class="btn btn-primary btn-sm" onclick="openDisputeDetail('${esc(f.dispute_id)}')">Inspect ${esc(f.dispute_id)}</button>`
                  : `<button class="btn btn-primary btn-sm" onclick="promoteFindingToDispute('${esc(f.id)}')">Open Dispute</button>`}
              </div>
            </div>
          `).join('') : ''}
          ${t.disputes.length ? t.disputes.map(d => `
            <div style="margin-top:6px;padding:8px;background:var(--bg-canvas);border-radius:6px;">
              <strong>${esc(d.id)}</strong> (${esc(d.status)}) — ${esc(d.summary || '')}
              <div style="margin-top:4px;"><button class="btn btn-secondary btn-sm" onclick="openDisputeDetail('${esc(d.id)}')">Open Investigation Workspace</button></div>
            </div>
          `).join('') : (!linkedFindings.length ? '<div style="color:var(--text-muted);margin-top:4px;">No active findings or disputes on file. If physical delivery differed from documents, click <b>Challenge / Dispute</b> above or ask the AI Copilot.</div>' : '')}
        </div>
      </div>
    </div>
  `;
}

/* ---------- 3. AI Insights (Proactive Findings Explorer) ---------- */
function renderAiInsightsPage(host) {
  const f = state.findingFilter || { severity: 'all', status: 'open' };
  let rows = state.intelSummary.findings || [];
  if (f.severity && f.severity !== 'all') rows = rows.filter(x => x.severity === f.severity);
  if (f.category && f.category !== 'all') rows = rows.filter(x => x.category === f.category);

  host.innerHTML = `
    <div class="page-header">
      <div><h1>Proactive AI Insights &amp; Findings</h1><p>Structured, prioritized discrepancies detected independently across POs, SO confirmations, GRNs, invoices, payments, and overdue SLAs.</p></div>
      <div class="header-actions">
        <button class="btn btn-secondary" onclick="runProactiveScanNow()"><i data-lucide="radar" width="14" height="14"></i> Re-Scan Ledger</button>
        <button class="btn btn-ai" onclick="openAiPanel()">Open AI Copilot</button>
      </div>
    </div>
    <div class="card">
      <div class="filter-bar">
        <select onchange="state.findingFilter.severity=this.value; renderCurrentPage();">
          <option value="all" ${f.severity === 'all' ? 'selected' : ''}>All Severities</option>
          <option value="Critical" ${f.severity === 'Critical' ? 'selected' : ''}>Critical</option>
          <option value="High" ${f.severity === 'High' ? 'selected' : ''}>High</option>
          <option value="Medium" ${f.severity === 'Medium' ? 'selected' : ''}>Medium</option>
          <option value="Low" ${f.severity === 'Low' ? 'selected' : ''}>Low</option>
        </select>
        ${f.category ? `<button class="btn btn-secondary btn-sm" onclick="delete state.findingFilter.category; renderCurrentPage();">Clear Category: ${esc(f.category)}</button>` : ''}
      </div>
      ${rows.length ? rows.map(ins => `
        <div style="border:1px solid var(--border);border-radius:8px;padding:12px;margin-bottom:10px;display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;">
          <div style="flex:1;min-width:260px;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              ${statusBadge(ins.severity)}
              <span class="badge">${esc(ins.id)}</span>
              ${statusBadge(ins.confidence_status)}
              <strong>${esc(ins.title)}</strong>
            </div>
            <div style="color:var(--text-secondary);margin-top:5px;font-size:12.5px;">${esc(ins.description)}</div>
            <div style="margin-top:6px;font-size:12px;color:var(--text-muted);">
              Expected: <strong>${esc(ins.expected_value || '—')}</strong> · Actual: <strong>${esc(ins.actual_value || '—')}</strong> · Exposure: <strong>${fmtInr(ins.financial_impact_inr)}</strong>
              <br>Recommended: ${esc(ins.recommended_action)}
            </div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            ${ins.invoice_number ? `<button class="btn btn-secondary btn-sm" onclick="openTransaction('${esc(ins.invoice_number)}')">Inspect Txn</button>` : ''}
            <button class="btn btn-secondary btn-sm" onclick="openFindingHistoryModal('${esc(ins.id)}')">History</button>
            <button class="btn btn-secondary btn-sm" onclick="openAddFindingContextModal('${esc(ins.id)}')">Add Context</button>
            ${ins.dispute_id
              ? `<button class="btn btn-primary btn-sm" onclick="openDisputeDetail('${esc(ins.dispute_id)}')">Dispute ${esc(ins.dispute_id)}</button>`
              : `<button class="btn btn-primary btn-sm" onclick="promoteFindingToDispute('${esc(ins.id)}')">Create Dispute</button>`}
          </div>
        </div>
      `).join('') : '<div style="padding:18px;color:var(--text-muted);">No open findings match the current filter.</div>'}
    </div>
  `;
}

/* ---------- 4. Procurement & Sales Pages ---------- */
function renderPurchaseOrdersPage(host) {
  const pos = state.records.purchase_orders || [];
  const vendorsById = Object.fromEntries((state.records.vendors || []).map(v => [v.id, v.name]));
  host.innerHTML = `
    <div class="page-header">
      <div><h1>Purchase Orders</h1><p>Agreed supplier quantities and unit rates logged by ${esc((state.records.shop || {}).shop_name || 'your store')}.</p></div>
      <div class="header-actions"><button class="btn btn-primary" onclick="openNewPoModal()"><i data-lucide="plus" width="15" height="15"></i> New Purchase Order</button></div>
    </div>
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>PO Number</th><th>Vendor</th><th>SKU</th><th>Product</th><th>Ordered Qty</th><th>Total Amount</th><th>Action</th></tr></thead>
          <tbody>
            ${pos.map(p => `
              <tr>
                <td class="tnum"><strong>${esc(p.po_number)}</strong></td>
                <td>${esc(vendorsById[p.vendor_id] || p.vendor_id)}</td>
                <td class="tnum">${esc(p.product_sku)}</td>
                <td>${esc(p.raw_product_name)}</td>
                <td class="tnum">${p.ordered_qty}</td>
                <td class="tnum"><strong>${fmtInr(p.total_amount_inr)}</strong></td>
                <td><button class="btn btn-secondary btn-sm" onclick="askAiWithContext({label:'PO ${esc(p.po_number)}', po_number:'${esc(p.po_number)}', vendor_id:'${esc(p.vendor_id)}'})">Ask AI</button></td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderSalesOrdersPage(host) {
  const sos = state.salesOrders || [];
  host.innerHTML = `
    <div class="page-header">
      <div><h1>Supplier Sales Orders (Confirmations)</h1><p>Compare supplier sales order confirmations against your Purchase Orders to catch rate, quantity, or SKU drift early.</p></div>
      <div class="header-actions"><button class="btn btn-primary" onclick="openRecordSoModal()"><i data-lucide="plus" width="15" height="15"></i> Record Supplier Confirmation</button></div>
    </div>
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>SO Number</th><th>PO Ref</th><th>Vendor</th><th>SKU</th><th>PO Qty / Confirmed</th><th>PO Rate / Confirmed</th><th>Terms</th><th>Status</th></tr></thead>
          <tbody>
            ${sos.length ? sos.map(s => `
              <tr>
                <td class="tnum"><strong>${esc(s.so_number)}</strong></td>
                <td class="tnum">${esc(s.po_number || '—')}</td>
                <td>${esc(s.vendor_name)}</td>
                <td class="tnum">${esc(s.product_sku)}</td>
                <td class="tnum">${s.po_qty ?? '—'} &rarr; <strong>${s.confirmed_qty}</strong> ${s.qty_diff ? `<span class="badge err">${s.qty_diff > 0 ? '+' : ''}${s.qty_diff}</span>` : ''}</td>
                <td class="tnum">${s.po_unit_price_inr != null ? fmtInr(s.po_unit_price_inr) : '—'} &rarr; <strong>${fmtInr(s.confirmed_unit_price_inr)}</strong> ${Math.abs(s.price_diff || 0) > 0.5 ? `<span class="badge err">${s.price_diff > 0 ? '+' : ''}${fmtInr(s.price_diff)}</span>` : ''}</td>
                <td style="font-size:12px;">${esc(s.delivery_terms || '—')}${s.notes ? `<div style="font-size:11px;color:var(--text-muted);">${esc(s.notes)}</div>` : ''}</td>
                <td>${statusBadge(s.confirmation_status)}</td>
              </tr>
            `).join('') : '<tr><td colspan="8" style="text-align:center;padding:24px;color:var(--text-muted);">No supplier order confirmations recorded yet.</td></tr>'}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderGoodsReceiptsPage(host) {
  const deliveries = state.records.deliveries || [];
  const vendorsById = Object.fromEntries((state.records.vendors || []).map(v => [v.id, v.name]));
  host.innerHTML = `
    <div class="page-header">
      <div><h1>Goods Receipts (GRN)</h1><p>Physical receiving counts, delivery conditions, and warehouse sign-offs.</p></div>
    </div>
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>GRN ID</th><th>Invoice</th><th>Vendor</th><th>Product</th><th>Delivered Qty</th><th>Condition</th><th>Signed By</th><th>Notes</th></tr></thead>
          <tbody>
            ${deliveries.map(d => `
              <tr class="clickable" onclick="openTransaction('${esc(d.invoice_number)}')">
                <td class="tnum"><strong>${esc(d.delivery_id)}</strong></td>
                <td class="tnum">${esc(d.invoice_number)}</td>
                <td>${esc(vendorsById[d.vendor_id] || d.vendor_id)}</td>
                <td>${esc(d.raw_product_name)}</td>
                <td class="tnum">${d.delivered_qty}</td>
                <td>${statusBadge(d.condition)}</td>
                <td>${esc(d.signed_by || '—')}</td>
                <td style="max-width:260px; color:var(--text-secondary);">${esc(d.notes || '—')}</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderInvoicesPage(host) {
  const txns = buildUnifiedTransactions();
  host.innerHTML = `
    <div class="page-header">
      <div><h1>Supplier Invoices</h1><p>Track invoice matching, GRN status, payment status, and open balances.</p></div>
      <div class="header-actions"><button class="btn btn-primary" onclick="openNewPoModal()"><i data-lucide="plus" width="15" height="15"></i> Add Invoice</button></div>
    </div>
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Invoice</th><th>PO</th><th>Vendor</th><th>Item</th><th>Amount</th><th>GRN</th><th>Payment</th><th>Outstanding</th><th>Actions</th></tr></thead>
          <tbody>
            ${txns.map(t => `
              <tr>
                <td class="tnum"><strong>${esc(t.invoice_number)}</strong></td>
                <td class="tnum">${esc(t.po_number)}</td>
                <td>${esc(t.vendor_name)}</td>
                <td>${esc(t.product_name)} (${t.invoiced_qty})</td>
                <td class="tnum">${fmtInr(t.amount_inr)}</td>
                <td>${statusBadge(t.grn_status)}</td>
                <td>${statusBadge(t.payment_status)}</td>
                <td class="tnum"><strong>${fmtInr(t.outstanding_inr)}</strong></td>
                <td style="white-space:nowrap;">
                  <button class="btn btn-secondary btn-sm" onclick="openTransaction('${esc(t.invoice_number)}')">View</button>
                  <button class="btn btn-ai btn-sm" onclick="askAiWithContext({label:'Invoice ${esc(t.invoice_number)}', invoice_number:'${esc(t.invoice_number)}', po_number:'${esc(t.po_number)}', vendor_id:'${esc(t.vendor_id)}'})">Ask AI</button>
                </td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

/* ---------- 5. Financial Management (Payment Reconciliation) ---------- */
function renderReconciliationPage(host) {
  const k = state.paySummary.kpis || {};
  const uncertain = state.paySummary.uncertain_allocations || [];
  const discrepancies = state.paySummary.discrepancies || [];
  const invs = state.paySummary.invoices || [];
  const vendors = state.records.vendors || [];

  host.innerHTML = `
    <div class="page-header">
      <div><h1>Payment Reconciliation</h1><p>Match supplier invoices against verified UPI, NEFT, IMPS receipts and bank statements.</p></div>
      <div class="header-actions">
        <button class="btn btn-primary" onclick="runReconcileNow()"><i data-lucide="refresh-cw" width="14" height="14"></i> Run Reconciliation Engine</button>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-top"><span>Total Invoiced</span></div><div class="kpi-val tnum">${fmtInr(k.total_invoiced_inr || 0)}</div></div>
      <div class="kpi-card"><div class="kpi-top"><span>Successfully Paid</span></div><div class="kpi-val tnum" style="color:var(--ok);">${fmtInr(k.total_paid_inr || 0)}</div></div>
      <div class="kpi-card"><div class="kpi-top"><span>Outstanding</span></div><div class="kpi-val tnum" style="color:var(--warn);">${fmtInr(k.total_outstanding_inr || 0)}</div></div>
      <div class="kpi-card"><div class="kpi-top"><span>Unmatched / Duplicate Alerts</span></div><div class="kpi-val tnum" style="color:var(--err);">${(k.unmatched_transactions || 0) + (k.duplicate_alerts || 0)}</div></div>
    </div>

    <div class="grid-3">
      <div class="card">
        <div class="card-title" style="margin-bottom:8px;">Upload Payment Receipt</div>
        <form onsubmit="uploadPaymentReceipt(event)" class="form-grid" style="grid-template-columns:1fr;">
          <div class="field"><label>Receipt Image / PDF</label><input type="file" id="pr_file" accept="image/*,.pdf" /></div>
          <div class="field">
            <label>Or Select Sample File</label>
            <select id="pr_sample">
              <option value="">None selected</option>
              <option value="1000260322.png">1000260322.png (Payment Receipt)</option>
              <option value="1000260321.png">1000260321.png (Payment Ledger)</option>
            </select>
          </div>
          <div class="field"><label>Invoice Hint (Optional)</label><input type="text" id="pr_inv" placeholder="e.g. INV-1027" /></div>
          <button class="btn btn-primary" type="submit">Extract &amp; Reconcile Receipt</button>
        </form>
        <pre id="pr_result" style="display:none;margin-top:8px;font-size:11px;background:var(--bg-canvas);padding:8px;border-radius:6px;max-height:150px;overflow:auto;"></pre>
      </div>

      <div class="card">
        <div class="card-title" style="margin-bottom:8px;">Upload Bank Statement</div>
        <form onsubmit="uploadBankStatement(event)" class="form-grid" style="grid-template-columns:1fr;">
          <div class="field"><label>CSV / Excel Statement</label><input type="file" id="bs_file" accept=".csv,.xlsx,.xls" /></div>
          <div class="field">
            <label>Or Select Sample File</label>
            <select id="bs_sample">
              <option value="">None selected</option>
              <option value="1000260331.csv">1000260331.csv (Statement CSV)</option>
            </select>
          </div>
          <div class="callout" style="font-size:11.5px;">Supports CSV/XLSX. Unmatched &amp; ambiguous lines are flagged for review rather than auto-settled.</div>
          <button class="btn btn-primary" type="submit">Import &amp; Match Statement</button>
        </form>
        <pre id="bs_result" style="display:none;margin-top:8px;font-size:11px;background:var(--bg-canvas);padding:8px;border-radius:6px;max-height:150px;overflow:auto;"></pre>
      </div>

      <div class="card">
        <div class="card-title" style="margin-bottom:8px;">Manual Payment Entry</div>
        <form onsubmit="submitManualPayment(event)" class="form-grid" style="grid-template-columns:1fr;">
          <div class="field"><label>Supplier</label><select id="mp_vendor">${vendors.map(v => `<option value="${esc(v.id)}">${esc(v.name)}</option>`).join('')}</select></div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div class="field"><label>Amount (₹)</label><input type="number" step="0.01" id="mp_amt" required placeholder="2400" /></div>
            <div class="field"><label>Mode</label><select id="mp_method"><option>UPI</option><option>NEFT</option><option>IMPS</option><option>Bank Transfer</option><option>Cash</option></select></div>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div class="field"><label>Invoice (Optional)</label><input type="text" id="mp_inv" placeholder="INV-1027" /></div>
            <div class="field"><label>UTR / Ref</label><input type="text" id="mp_utr" placeholder="Optional" /></div>
          </div>
          <input type="hidden" id="mp_date" />
          <button class="btn btn-secondary" type="submit">Record Manual Payment</button>
        </form>
      </div>
    </div>

    ${uncertain.length ? `
      <div class="card" style="border-color:var(--warn-border); background:#fffdf7;">
        <div class="card-title" style="color:var(--warn); margin-bottom:10px;">Uncertain Payment Matches Awaiting Confirmation (${uncertain.length})</div>
        ${uncertain.map(u => `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;padding:10px;border:1px solid var(--border);border-radius:8px;background:#fff;margin-bottom:8px;">
            <div>
              <strong>${esc(u.payment_id)}</strong> (${fmtInr(u.payment_amount_inr)}, ${esc(u.utr_reference)}) &rarr; <strong>${esc(u.invoice_number)}</strong> (${fmtInr(u.allocated_amount_inr)})
              <div style="font-size:12px;color:var(--text-muted);">${esc(u.match_method)} · Confidence ${(u.match_confidence * 100).toFixed(0)}% · ${esc(u.notes)}</div>
            </div>
            <div style="display:flex;gap:6px;">
              <button class="btn btn-success btn-sm" onclick="confirmAlloc(${u.id}, 'approve')">Confirm Match</button>
              <button class="btn btn-danger btn-sm" onclick="confirmAlloc(${u.id}, 'reject')">Reject</button>
            </div>
          </div>
        `).join('')}
      </div>
    ` : ''}

    ${discrepancies.length ? `
      <div class="card">
        <div class="card-title" style="margin-bottom:10px;">Payment Discrepancies &amp; Duplicate Alerts (${discrepancies.length})</div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Type</th><th>Invoice</th><th>Vendor</th><th>Expected</th><th>Actual</th><th>Diff</th><th>Reason &amp; Action</th></tr></thead>
            <tbody>
              ${discrepancies.map(d => `
                <tr>
                  <td>${statusBadge(d.type)}</td>
                  <td class="tnum"><strong>${esc(d.invoice_number)}</strong></td>
                  <td>${esc(d.vendor_name)}</td>
                  <td class="tnum">${fmtInr(d.expected_amount)}</td>
                  <td class="tnum">${fmtInr(d.actual_amount)}</td>
                  <td class="tnum"><strong>${fmtInr(d.difference)}</strong></td>
                  <td>${esc(d.reason)}<div style="font-size:11.5px;color:var(--text-muted);">&rarr; ${esc(d.recommended_action)}</div></td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      </div>
    ` : ''}

    <div class="card">
      <div class="card-title" style="margin-bottom:10px;">Invoice-to-Payment Mapping</div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Invoice</th><th>Vendor</th><th>Order</th><th>GRN Status</th><th>Amount</th><th>Paid</th><th>Outstanding</th><th>Payment Status</th><th>Allocations</th></tr></thead>
          <tbody>
            ${invs.map(inv => `
              <tr>
                <td class="tnum"><strong>${esc(inv.invoice_number)}</strong></td>
                <td>${esc(inv.vendor_name)}</td>
                <td>${statusBadge(inv.order_status)}</td>
                <td>${statusBadge(inv.grn_status)}</td>
                <td class="tnum">${fmtInr(inv.invoice_amount_inr)}</td>
                <td class="tnum">${fmtInr(inv.successful_paid_inr)}</td>
                <td class="tnum"><strong>${fmtInr(inv.outstanding_inr)}</strong></td>
                <td>${statusBadge(inv.payment_status)}</td>
                <td style="font-size:11.5px;">${(inv.allocations || []).map(a => `${esc(a.payment_id)}: ${fmtInr(a.amount_inr)} (${esc(a.allocation_status)})`).join('<br>') || '—'}</td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderOutstandingPage(host) {
  const dueInvs = (state.paySummary.invoices || []).filter(i => ['UNPAID', 'PARTIALLY_PAID', 'OVERPAID'].includes(i.payment_status) || i.outstanding_inr > 0.01);
  host.innerHTML = `
    <div class="page-header">
      <div><h1>Outstanding Payments</h1><p>Unpaid, partially paid, and overpaid invoices requiring settlement or supplier adjustment.</p></div>
      <div class="header-actions"><button class="btn btn-primary" onclick="navigate('reconciliation')">Go to Reconciliation</button></div>
    </div>
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Invoice</th><th>Vendor</th><th>Invoice Amount</th><th>Paid</th><th>Outstanding</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>
            ${dueInvs.length ? dueInvs.map(i => `
              <tr>
                <td class="tnum"><strong>${esc(i.invoice_number)}</strong></td>
                <td>${esc(i.vendor_name)}</td>
                <td class="tnum">${fmtInr(i.invoice_amount_inr)}</td>
                <td class="tnum">${fmtInr(i.successful_paid_inr)}</td>
                <td class="tnum" style="color:var(--warn);"><strong>${fmtInr(i.outstanding_inr)}</strong></td>
                <td>${statusBadge(i.payment_status)}</td>
                <td>
                  <button class="btn btn-ai btn-sm" onclick="askAiWithContext({label:'Invoice ${esc(i.invoice_number)}', invoice_number:'${esc(i.invoice_number)}', vendor_id:'${esc(i.vendor_id)}'}, 'Why is ${esc(i.invoice_number)} showing as ${esc(i.payment_status)}?')">Ask AI</button>
                </td>
              </tr>
            `).join('') : '<tr><td colspan="7" style="text-align:center;padding:24px;color:var(--text-muted);">No outstanding invoice balances.</td></tr>'}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderPaymentHistoryPage(host) {
  const txns = state.paySummary.transactions || [];
  const unmatched = state.paySummary.unmatched_payments || [];
  host.innerHTML = `
    <div class="page-header">
      <div><h1>Payment History</h1><p>All verified receipts, bank statement lines, manual records, and conversational claims.</p></div>
    </div>
    ${unmatched.length ? `<div class="callout warn" style="margin-bottom:16px;"><i data-lucide="alert-triangle" width="16" height="16"></i><div><strong>${unmatched.length} Unmatched Payment(s):</strong> Allocate verified payments to invoices below.</div></div>` : ''}
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Payment ID</th><th>UTR / Reference</th><th>Vendor / Payee</th><th>Method</th><th>Amount</th><th>Source</th><th>Evidence</th><th>Status</th><th>Allocations / Action</th></tr></thead>
          <tbody>
            ${txns.map(t => `
              <tr>
                <td class="tnum"><strong>${esc(t.payment_id)}</strong></td>
                <td class="tnum">${esc(t.utr_reference)}<div style="font-size:10.5px;color:var(--text-muted);">${esc(t.beneficiary_account_masked || '')}</div></td>
                <td>${esc(t.vendor_name || t.payee_name || 'Unidentified')}</td>
                <td>${esc(t.method)}</td>
                <td class="tnum"><strong>${fmtInr(t.amount_inr)}</strong></td>
                <td>${esc(t.source_type)}</td>
                <td>${t.evidence_verified ? '<span class="badge ok">Verified</span>' : '<span class="badge warn">Unverified</span>'}</td>
                <td>${statusBadge(t.is_duplicate ? 'DUPLICATE' : t.status)}</td>
                <td style="font-size:11.5px;">
                  ${(t.allocations || []).map(a => `${esc(a.invoice_number)}: ${fmtInr(a.allocated_amount_inr)} [${esc(a.status)}]`).join('<br>') ||
                    (t.evidence_verified && !t.is_duplicate && !['failed', 'reversed'].includes(t.status)
                      ? `<button class="btn btn-secondary btn-sm" onclick="openAllocateModal('${esc(t.payment_id)}', ${t.amount_inr})">Allocate</button>`
                      : '<span style="color:var(--text-muted);">Excluded</span>')}
                </td>
              </tr>
            `).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

/* ---------- 6. Resolution Management (Disputes / Approvals / Resolved) ---------- */
async function runSampleEvidenceCase(inputFormat, filePath, vendorId) {
  const res = await fetch('/api/disputes/submit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      input_format: inputFormat,
      submitted_by: 'buyer',
      file_path: filePath,
      vendor_id: vendorId || undefined,
      raw_input: '',
    }),
  }).then(r => r.json());
  await loadAllData();
  if (res && res.id) openDisputeDetail(res.id);
}

function renderDisputesPage(host, filterMode) {
  if (filterMode === 'pending') {
    renderPendingApprovalsQueue(host);
    return;
  }
  const list = filterMode === 'resolved'
    ? state.disputes.filter(d => d.status === 'RESOLVED')
    : state.disputes;

  const selected = list.find(d => d.id === state.selectedDisputeId) || list[0] || null;
  const heading = filterMode === 'resolved' ? 'Resolved Cases' : 'Disputes Investigation';
  const sub = filterMode === 'resolved'
    ? 'Completed and human-approved supplier resolutions with full audit history.'
    : 'Investigate delivery discrepancies, examine multimodal evidence, and execute human-approved resolutions.';

  host.innerHTML = `
    <div class="page-header">
      <div><h1>${heading}</h1><p>${sub}</p></div>
      <div class="header-actions">
        ${filterMode !== 'resolved' ? `
          <button class="btn btn-secondary" onclick="runSampleEvidenceCase('audio', 'sample_data/files/1000260345.m4a', 'VND-ABC')">
            <i data-lucide="mic" width="14" height="14"></i> Voice: 1000260345.m4a (To ABC)
          </button>
          <button class="btn btn-secondary" onclick="runSampleEvidenceCase('audio', 'sample_data/files/1000260343.m4a', 'VND-KAV')">
            <i data-lucide="mic" width="14" height="14"></i> Voice: 1000260343.m4a (To Kaveri)
          </button>
          <button class="btn btn-secondary" onclick="runSampleEvidenceCase('image', 'sample_data/files/1000260342.jpg', 'VND-ABC')">
            <i data-lucide="image" width="14" height="14"></i> Note: 1000260342.jpg (To ABC)
          </button>
        ` : ''}
        <button class="btn btn-primary" onclick="openChallengeModal('', '')"><i data-lucide="plus" width="15" height="15"></i> Open New Dispute</button>
      </div>
    </div>
    <div class="split-layout">
      <div class="card">
        <div class="table-wrap">
          <table>
            <thead><tr><th>Dispute ID</th><th>Vendor</th><th>Invoice</th><th>Category</th><th>Impact</th><th>Status</th></tr></thead>
            <tbody>
              ${list.length ? list.map(d => `
                <tr class="clickable ${selected && selected.id === d.id ? 'selected' : ''}"
                    onclick="state.selectedDisputeId='${esc(d.id)}'; setAiContext({label:'Dispute ${esc(d.id)} · ${esc(d.invoice_number || '')}', dispute_id:'${esc(d.id)}', invoice_number:'${esc(d.invoice_number || '')}', po_number:'${esc(d.po_number || '')}', vendor_id:'${esc(d.vendor_id || '')}'}); renderCurrentPage();">
                  <td class="tnum"><strong>${esc(d.id)}</strong></td>
                  <td>${esc(d.vendor_name || d.vendor_id || '—')}</td>
                  <td class="tnum">${esc(d.invoice_number || 'Unlinked')}</td>
                  <td>${esc((d.category || '').replaceAll('_', ' '))}</td>
                  <td class="tnum">${fmtInr((d.findings || {}).financial_impact_inr || 0)}</td>
                  <td>${statusBadge(d.status)}</td>
                </tr>
              `).join('') : `<tr><td colspan="6" style="text-align:center;padding:24px;color:var(--text-muted);">${filterMode === 'resolved' ? 'No resolved cases yet. Approve a pending dispute to archive it here.' : 'No disputes logged yet. Click <b>Test Voice Note (1000260343.m4a)</b>, <b>Test Handwritten Note (1000260342.jpg)</b>, or <b>Open New Dispute</b> above.'}</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
      <div>
        ${selected ? renderDisputeWorkspace(selected) : '<div class="card">Select or submit a dispute to review multimodal evidence and AI findings.</div>'}
      </div>
    </div>
  `;
}

function renderPendingApprovalsQueue(host) {
  const pendingDisputes = state.disputes.filter(d => ['AWAITING_APPROVAL', 'ON_HOLD', 'AWAITING_CLARIFICATION'].includes(d.status));
  const uncertainPayments = state.paySummary.uncertain_allocations || [];

  host.innerHTML = `
    <div class="page-header">
      <div><h1>Pending Approvals Queue</h1><p>Human-in-the-loop sign-off gate for dispute actions and uncertain payment allocations.</p></div>
      <div class="header-actions"><button class="btn btn-secondary" onclick="navigate('disputes')">All Disputes</button></div>
    </div>

    ${!pendingDisputes.length && !uncertainPayments.length ? `
      <div class="card" style="text-align:center; padding:32px; color:var(--text-muted);">
        No items awaiting human approval right now. Submit an issue from <b>Disputes Investigation</b> or <b>AI Copilot</b>, or upload a bank statement in <b>Payment Reconciliation</b>.
      </div>
    ` : ''}

    ${pendingDisputes.map(d => {
      const f = d.findings || {};
      const p = d.proposed_resolution || {};
      const pendingAction = (d.actions || []).find(a => a.approval_status === 'pending');
      return `
        <div class="card" style="border-left:4px solid var(--warn);">
          <div class="card-header">
            <div>
              <div class="card-title">${esc(d.id)} · ${esc(d.vendor_name || 'Vendor')} (${esc(d.invoice_number || 'Unlinked')})</div>
              <div class="card-sub">${esc((d.category || '').replaceAll('_', ' '))} · Financial Impact: <strong>${fmtInr(f.financial_impact_inr || 0)}</strong></div>
            </div>
            <div style="display:flex;gap:8px;align-items:center;">
              ${statusBadge(d.status)}
              <button class="btn btn-secondary btn-sm" onclick="openDisputeDetail('${esc(d.id)}')">Inspect Full Evidence</button>
            </div>
          </div>
          <div style="font-size:12.5px;color:var(--text-secondary);margin-bottom:10px;">${esc(p.summary || d.summary || '')}</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button class="btn btn-success btn-sm" onclick="approveDispute('${esc(d.id)}','approve','credit_note')">Approve Credit Note</button>
            <button class="btn btn-primary btn-sm" onclick="approveDispute('${esc(d.id)}','approve','replacement_order')">Approve Replacement</button>
            <button class="btn btn-secondary btn-sm" onclick="approveDispute('${esc(d.id)}','reject')">Request Supplier Clarification</button>
            ${pendingAction ? `<span class="badge warn">Gate: ${esc(pendingAction.action_type)} (${fmtInr(pendingAction.amount_inr)})</span>` : ''}
          </div>
        </div>
      `;
    }).join('')}

    ${uncertainPayments.map(u => `
      <div class="card" style="border-left:4px solid var(--brand);">
        <div class="card-header">
          <div>
            <div class="card-title">Payment Allocation Match: ${esc(u.payment_id)} &rarr; ${esc(u.invoice_number)}</div>
            <div class="card-sub">Amount: ${fmtInr(u.allocated_amount_inr)} · UTR: ${esc(u.utr_reference)} · Confidence: ${(u.match_confidence * 100).toFixed(0)}%</div>
          </div>
          <span class="badge warn">Awaiting Confirmation</span>
        </div>
        <div style="font-size:12.5px;color:var(--text-secondary);margin-bottom:10px;">${esc(u.notes || u.match_method)}</div>
        <div style="display:flex;gap:8px;">
          <button class="btn btn-success btn-sm" onclick="confirmAlloc(${u.id}, 'approve')">Confirm Match</button>
          <button class="btn btn-danger btn-sm" onclick="confirmAlloc(${u.id}, 'reject')">Reject Match</button>
        </div>
      </div>
    `).join('')}
  `;
}

function renderDisputeWorkspace(d) {
  const f = d.findings || {};
  const r = d.rule_evaluation || {};
  const p = d.proposed_resolution || {};
  const pendingAction = (d.actions || []).find(a => a.approval_status === 'pending');

  return `
    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">${esc(d.id)} · ${esc(d.vendor_name || 'Vendor')}</div>
          <div class="card-sub">Category: ${esc((d.category || '').replaceAll('_', ' '))} · PO: ${esc(d.po_number || 'N/A')} · Invoice: ${esc(d.invoice_number || 'N/A')}</div>
        </div>
        <div style="display:flex;gap:6px;align-items:center;">
          ${statusBadge(d.status)}
          <button class="btn btn-ai btn-sm" onclick="askAiWithContext({label:'Dispute ${esc(d.id)}', dispute_id:'${esc(d.id)}', invoice_number:'${esc(d.invoice_number || '')}', vendor_id:'${esc(d.vendor_id || '')}'})">Ask AI</button>
        </div>
      </div>

      <div class="kpi-grid" style="grid-template-columns:repeat(5,1fr); gap:8px; margin-bottom:14px;">
        <div style="border:1px solid var(--border);border-radius:7px;padding:8px;"><div style="font-size:10.5px;color:var(--text-muted);">Ordered</div><strong class="tnum">${f.ordered_qty ?? '—'}</strong></div>
        <div style="border:1px solid var(--border);border-radius:7px;padding:8px;"><div style="font-size:10.5px;color:var(--text-muted);">Invoiced</div><strong class="tnum">${f.invoiced_qty ?? '—'}</strong></div>
        <div style="border:1px solid var(--border);border-radius:7px;padding:8px;"><div style="font-size:10.5px;color:var(--text-muted);">Delivered</div><strong class="tnum">${f.delivered_qty ?? '—'}</strong></div>
        <div style="border:1px solid var(--border);border-radius:7px;padding:8px;"><div style="font-size:10.5px;color:var(--text-muted);">Paid</div><strong class="tnum">${f.paid_total_inr != null ? fmtInr(f.paid_total_inr) : '—'}</strong></div>
        <div style="border:1px solid var(--warn-border);background:var(--warn-bg);border-radius:7px;padding:8px;"><div style="font-size:10.5px;color:var(--warn);">Impact</div><strong class="tnum" style="color:var(--warn);">${fmtInr(f.financial_impact_inr || 0)}</strong></div>
      </div>

      <div style="margin-bottom:12px;">
        <strong style="font-size:12px;color:var(--text-muted);text-transform:uppercase;">AI Investigation Findings</strong>
        <div style="background:var(--bg-canvas);border:1px solid var(--border);border-radius:8px;padding:10px;margin-top:4px;font-size:12.5px;white-space:pre-line;">
          ${esc((f.summary_points || [d.summary]).join('\n'))}
        </div>
      </div>

      ${(d.evidence || []).length ? `
        <div style="margin-bottom:12px;">
          <strong style="font-size:12px;color:var(--text-muted);text-transform:uppercase;">Supporting Evidence (${d.evidence.length})</strong>
          ${d.evidence.map(ev => {
            const url = fileUrlFor(ev.file_path);
            const ext = url ? url.split('.').pop().toLowerCase() : '';
            let media = '';
            if (url && ['png','jpg','jpeg','webp'].includes(ext)) media = `<img src="${url}" style="max-width:220px;border-radius:6px;border:1px solid var(--border);margin-top:6px;display:block;" />`;
            else if (url && ['wav','m4a','mp3','ogg','webm'].includes(ext)) media = `<audio controls src="${url}" style="margin-top:6px;max-width:100%;height:32px;"></audio>`;
            else if (url) media = `<div style="margin-top:4px;"><a href="${url}" target="_blank" style="color:var(--brand);font-weight:600;">Open Document</a></div>`;
            return `<div style="border:1px solid var(--border);border-radius:8px;padding:9px;margin-top:5px;font-size:12px;">
              <strong>${esc(ev.submitted_by)}</strong> · ${esc(ev.input_format)} · Readability: ${(Number(ev.readability_score || 1) * 100).toFixed(0)}%
              <div style="color:var(--text-secondary);margin-top:3px;">${esc((ev.extracted_text || ev.raw_content || '').slice(0, 220))}</div>
              ${media}
            </div>`;
          }).join('')}
        </div>
      ` : ''}

      <div style="border:1px solid var(--border);border-radius:8px;padding:10px;margin-bottom:12px;font-size:12.5px;">
        <strong>Recommended Resolution</strong>
        <div style="margin-top:4px;color:var(--text-secondary);">${esc(p.summary || 'Pending investigation findings')}</div>
        <div style="margin-top:6px;font-size:11.5px;color:var(--text-muted);">Agreement: ${esc(r.agreement_id || 'DEFAULT')} · Violations: ${esc((r.violations || []).join(', ') || 'None')}</div>
      </div>

      ${d.vendor_id ? `
        <div style="border:1px solid var(--brand-border);background:var(--brand-soft);border-radius:8px;padding:10px;margin-bottom:12px;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <strong style="font-size:12px;color:var(--brand);">Send Message to Vendor (Mock API)</strong>
            <span style="font-size:11.5px;color:var(--text-secondary);">
              ${d.routed_contact && d.routed_contact.phone ? `${esc(d.routed_contact.contact_name)} (${esc(d.routed_contact.role)}) · ${esc(d.routed_contact.phone)}` : esc(d.vendor_name || '')}
            </span>
          </div>
          <textarea id="disp_msg_${esc(d.id)}" rows="2" style="width:100%;font-size:12px;margin-bottom:6px;">${esc(d.supplier_message || d.summary || '')}</textarea>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <span id="disp_msg_status_${esc(d.id)}" style="font-size:11.5px;color:var(--ok);font-weight:600;"></span>
            <button type="button" class="btn btn-primary btn-sm" onclick="sendDisputeVendorMessage('${esc(d.id)}','${esc(d.vendor_id)}','${esc((d.routed_contact && d.routed_contact.id) || '')}')">
              <i data-lucide="send" width="13" height="13"></i> Send Message
            </button>
          </div>
        </div>
      ` : ''}

      ${pendingAction ? `
        <div style="border:1px solid var(--warn-border);background:var(--warn-bg);border-radius:8px;padding:12px;margin-bottom:12px;">
          <strong style="color:var(--warn);">Human Approval Gate · ${esc(pendingAction.action_type)} (${fmtInr(pendingAction.amount_inr)})</strong>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">
            <button class="btn btn-success btn-sm" onclick="approveDispute('${esc(d.id)}','approve','credit_note')">Approve Credit Note</button>
            <button class="btn btn-primary btn-sm" onclick="approveDispute('${esc(d.id)}','approve','replacement_order')">Approve Replacement</button>
            <button class="btn btn-secondary btn-sm" onclick="approveDispute('${esc(d.id)}','reject')">Request Supplier Clarification</button>
            ${d.status !== 'RESOLVED' ? `<button class="btn btn-warn btn-sm" onclick="approveDispute('${esc(d.id)}','approve')">Mark as Resolved</button>` : ''}
          </div>
        </div>
      ` : ''}

      <form onsubmit="submitCounterEvidence(event, '${esc(d.id)}')" style="border-top:1px solid var(--border);padding-top:12px;margin-bottom:12px;">
        <strong style="font-size:12px;display:block;margin-bottom:6px;">Add Shopkeeper / Supplier Evidence</strong>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <input type="text" id="ev_text_${esc(d.id)}" placeholder="Add clarification or delivery note..." style="flex:1;min-width:180px;" />
          <input type="file" id="ev_file_${esc(d.id)}" style="width:175px;" />
          <button class="btn btn-secondary btn-sm" type="submit">Attach &amp; Reassess</button>
        </div>
      </form>

      <div style="border-top:1px solid var(--border);padding-top:12px;font-size:12px;">
        <strong style="display:block;margin-bottom:6px;">Supplier Response &amp; Workflow Lifecycle</strong>
        ${d.supplier_response ? `<div class="callout ok" style="margin-bottom:8px;"><strong>Latest Supplier Reply:</strong> ${esc(d.supplier_response)}</div>` : ''}
        <form onsubmit="recordSupplierResponseSubmit(event, '${esc(d.id)}')" style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
          <input type="text" id="sr_text_${esc(d.id)}" placeholder="Log supplier reply (e.g. Supplier promised replacement tomorrow)..." style="flex:1;min-width:200px;" required />
          <select id="sr_next_${esc(d.id)}">
            <option value="UNDER_REVIEW">Under Review</option>
            <option value="RESOLUTION_PROPOSED">Resolution Proposed</option>
            <option value="AWAITING_SUPPLIER">Awaiting Supplier</option>
          </select>
          <button class="btn btn-secondary btn-sm" type="submit">Log Supplier Response</button>
        </form>
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          <span style="color:var(--text-muted);">Transition:</span>
          <button type="button" class="btn btn-secondary btn-sm" onclick="transitionDisputeSubmit('${esc(d.id)}','AWAITING_SUPPLIER', 2)">Mark Awaiting Supplier (2d follow-up)</button>
          <button type="button" class="btn btn-secondary btn-sm" onclick="transitionDisputeSubmit('${esc(d.id)}','AWAITING_SHOPKEEPER')">Awaiting Shopkeeper</button>
          <button type="button" class="btn btn-secondary btn-sm" onclick="transitionDisputeSubmit('${esc(d.id)}','RESOLUTION_PROPOSED')">Resolution Proposed</button>
        </div>
      </div>
    </div>
  `;
}

/* ---------- 7. Vendors & Customers ---------- */
function renderVendorsPage(host) {
  const vendors = state.records.vendors || [];
  const txns = buildUnifiedTransactions();
  const vendorStats = vendors.map(v => {
    const vPos = (state.records.purchase_orders || []).filter(p => p.vendor_id === v.id);
    const vTxns = txns.filter(t => t.vendor_id === v.id);
    const totalPurchase = vPos.reduce((s, p) => s + Number(p.total_amount_inr || 0), 0);
    const totalPaid = vTxns.reduce((s, t) => s + Number(t.paid_inr || 0), 0);
    const outstanding = vTxns.reduce((s, t) => s + Math.max(0, Number(t.outstanding_inr || 0)), 0);
    const vFindings = (state.intelSummary.findings || []).filter(f => f.vendor_id === v.id);
    const pendingCredits = state.disputes.filter(d => d.vendor_id === v.id && d.status !== 'RESOLVED').reduce((s, d) => s + Number((d.findings || {}).financial_impact_inr || 0), 0);
    const recurring = {};
    vFindings.forEach(f => { recurring[f.category] = (recurring[f.category] || 0) + 1; });
    return { ...v, txnCount: vTxns.length, totalPurchase, totalPaid, outstanding, pendingCredits, vFindings, recurring, vTxns };
  });
  const selected = vendorStats.find(v => v.id === state.selectedVendorId) || vendorStats[0] || null;

  host.innerHTML = `
    <div class="page-header">
      <div><h1>Vendors &amp; Customers</h1><p>Manage suppliers, role-based contacts, SLAs, purchase exposure, and vendor history.</p></div>
      <div class="header-actions"><button class="btn btn-primary" onclick="openAddVendorModal()"><i data-lucide="plus" width="15" height="15"></i> Add Vendor</button></div>
    </div>
    <div class="split-layout">
      <div class="card">
        <div class="table-wrap">
          <table>
            <thead><tr><th>Vendor</th><th>Contacts</th><th>Txns</th><th>Purchase Value</th><th>Outstanding</th><th>Open Disputes</th><th>Status</th></tr></thead>
            <tbody>
              ${vendorStats.map(v => `
                <tr class="clickable ${selected && selected.id === v.id ? 'selected' : ''}"
                    onclick="state.selectedVendorId='${esc(v.id)}'; setAiContext({label:'Vendor ${esc(v.name)}', vendor_id:'${esc(v.id)}'}); renderCurrentPage();">
                  <td><strong>${esc(v.name)}</strong><div style="font-size:11px;color:var(--text-muted);">${esc(joinMeta(v.category, v.city))}</div></td>
                  <td class="tnum">${(v.contacts || []).length}</td>
                  <td class="tnum">${v.txnCount}</td>
                  <td class="tnum">${fmtInr(v.totalPurchase)}</td>
                  <td class="tnum" style="color:${v.outstanding > 0 ? 'var(--warn)' : 'var(--ok)'};"><strong>${fmtInr(v.outstanding)}</strong></td>
                  <td class="tnum">${v.open_disputes}</td>
                  <td><span class="badge ok">Active</span></td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      </div>
      <div>
        ${selected ? `
          <div class="card">
            <div class="card-header">
              <div><div class="card-title">${esc(selected.name)}</div><div class="card-sub">${esc(joinMeta(selected.category, selected.city))} · Lang: ${esc((selected.default_language || 'en').toUpperCase())}</div></div>
              <button class="btn btn-ai btn-sm" onclick="askAiWithContext({label:'Vendor ${esc(selected.name)}', vendor_id:'${esc(selected.id)}'})">Ask AI</button>
            </div>
            <div class="kpi-grid" style="grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:12px;">
              <div style="border:1px solid var(--border);border-radius:7px;padding:8px;"><div style="font-size:10.5px;color:var(--text-muted);">Purchases</div><strong class="tnum">${fmtInr(selected.totalPurchase)}</strong></div>
              <div style="border:1px solid var(--border);border-radius:7px;padding:8px;"><div style="font-size:10.5px;color:var(--text-muted);">Paid</div><strong class="tnum" style="color:var(--ok);">${fmtInr(selected.totalPaid)}</strong></div>
              <div style="border:1px solid var(--border);border-radius:7px;padding:8px;"><div style="font-size:10.5px;color:var(--text-muted);">Outstanding</div><strong class="tnum" style="color:var(--warn);">${fmtInr(selected.outstanding)}</strong></div>
              <div style="border:1px solid var(--border);border-radius:7px;padding:8px;"><div style="font-size:10.5px;color:var(--text-muted);">Open Findings</div><strong class="tnum" style="color:var(--err);">${selected.vFindings.length}</strong></div>
            </div>
            <div style="border:1px solid var(--border);border-radius:8px;padding:9px;margin-bottom:12px;font-size:12px;background:var(--bg-canvas);">
              <strong>Factual Discrepancy Summary:</strong>
              ${selected.txnCount >= 2
                ? (Object.keys(selected.recurring).length
                    ? Object.entries(selected.recurring).map(([k, c]) => `<span class="badge warn" style="margin:2px;">${esc(k.replaceAll('_', ' '))} (${c})</span>`).join(' ')
                    : 'No active recurring discrepancies.')
                : 'Insufficient transaction history for recurring pattern analysis.'}
              ${selected.pendingCredits > 0 ? `<div style="margin-top:4px;color:var(--warn);">Pending dispute / credit exposure: <strong>${fmtInr(selected.pendingCredits)}</strong></div>` : ''}
            </div>
            <strong style="font-size:12px;color:var(--text-muted);text-transform:uppercase;">Role-Based Contacts (${(selected.contacts || []).length})</strong>
            <div style="margin:6px 0 12px;display:flex;flex-direction:column;gap:6px;">
              ${(selected.contacts || []).map(c => `
                <div style="border:1px solid var(--border);border-radius:7px;padding:8px 10px;display:flex;justify-content:space-between;align-items:center;font-size:12px;gap:8px;">
                  <div><strong>${esc(c.contact_name)}</strong> (${esc(c.phone)})<div style="color:var(--text-muted);">Handles: ${(c.handles_categories || []).join(', ') || 'General'}</div></div>
                  <div style="display:flex;align-items:center;gap:6px;">
                    <span class="badge brand">${esc(c.role)}</span>
                    <button class="btn btn-primary btn-sm" type="button" onclick="openSendVendorMessageModal({vendorId:'${esc(selected.id)}', contactId:'${esc(c.id)}'})">Send Message</button>
                  </div>
                </div>
              `).join('')}
            </div>
            <form onsubmit="addVendorContactSubmit(event, '${esc(selected.id)}')" style="border-top:1px solid var(--border);padding-top:10px;margin-bottom:14px;">
              <strong style="font-size:12px;display:block;margin-bottom:6px;">Add Contact Person</strong>
              <div style="display:grid;grid-template-columns:1fr 110px 120px auto;gap:6px;">
                <input type="text" id="vc_name" placeholder="Name" required />
                <select id="vc_role"><option value="supply">Supply</option><option value="accounts">Accounts</option><option value="sales">Sales</option><option value="dispatch">Dispatch</option></select>
                <input type="text" id="vc_phone" placeholder="+91-..." />
                <button class="btn btn-secondary btn-sm" type="submit">Add</button>
              </div>
            </form>
            <strong style="font-size:12px;color:var(--text-muted);text-transform:uppercase;">Invoices &amp; History (${selected.vTxns.length})</strong>
            <div class="table-wrap" style="margin-top:6px;">
              <table>
                <thead><tr><th>Invoice</th><th>Amount</th><th>Outstanding</th><th>Status</th></tr></thead>
                <tbody>
                  ${selected.vTxns.map(t => `<tr class="clickable" onclick="openTransaction('${esc(t.invoice_number)}')"><td class="tnum">${esc(t.invoice_number)}</td><td class="tnum">${fmtInr(t.amount_inr)}</td><td class="tnum">${fmtInr(t.outstanding_inr)}</td><td>${statusBadge(t.payment_status)}</td></tr>`).join('')}
                </tbody>
              </table>
            </div>
          </div>
        ` : ''}
      </div>
    </div>
  `;
}

/* ---------- 8. Reports & Analytics ---------- */
function renderReportsPage(host) {
  const txns = buildUnifiedTransactions();
  const vendors = state.records.vendors || [];
  const totalInvoiced = txns.reduce((s, t) => s + Number(t.amount_inr || 0), 0);
  const totalPaid = txns.reduce((s, t) => s + Number(t.paid_inr || 0), 0);
  const cleanCount = txns.filter(t => t.reconciliation_status === 'Matched').length;
  const accuracy = txns.length ? Math.round((cleanCount / txns.length) * 100) : 100;

  host.innerHTML = `
    <div class="page-header">
      <div><h1>Reports &amp; Analytics</h1><p>Supplier performance, reconciliation accuracy, and financial settlement trends.</p></div>
    </div>
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-top"><span>Clean Three-Way Match Rate</span></div><div class="kpi-val tnum">${accuracy}%</div><div class="kpi-sub">${cleanCount} / ${txns.length} matched without variance</div></div>
      <div class="kpi-card"><div class="kpi-top"><span>Settlement Ratio</span></div><div class="kpi-val tnum">${totalInvoiced ? Math.round((totalPaid / totalInvoiced) * 100) : 0}%</div><div class="kpi-sub">${fmtInr(totalPaid)} of ${fmtInr(totalInvoiced)}</div></div>
      <div class="kpi-card"><div class="kpi-top"><span>Total Financial Exposure (Disputes)</span></div><div class="kpi-val tnum" style="color:var(--warn);">${fmtInr(state.disputes.reduce((s, d) => s + Number((d.findings || {}).financial_impact_inr || 0), 0))}</div></div>
      <div class="kpi-card"><div class="kpi-top"><span>Resolution Closure Rate</span></div><div class="kpi-val tnum">${state.disputes.length ? Math.round((state.disputes.filter(d => d.status === 'RESOLVED').length / state.disputes.length) * 100) : 100}%</div></div>
    </div>
    <div class="card">
      <div class="card-title" style="margin-bottom:10px;">Supplier Performance Scorecard</div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Vendor</th><th>Invoices</th><th>Total Invoiced</th><th>Verified Paid</th><th>Outstanding</th><th>Disputes</th><th>Match Health</th></tr></thead>
          <tbody>
            ${vendors.map(v => {
              const vt = txns.filter(t => t.vendor_id === v.id);
              const invSum = vt.reduce((s, t) => s + t.amount_inr, 0);
              const paidSum = vt.reduce((s, t) => s + t.paid_inr, 0);
              const outSum = vt.reduce((s, t) => s + Math.max(0, t.outstanding_inr), 0);
              const vDisps = state.disputes.filter(d => d.vendor_id === v.id).length;
              return `<tr><td><strong>${esc(v.name)}</strong></td><td class="tnum">${vt.length}</td><td class="tnum">${fmtInr(invSum)}</td><td class="tnum">${fmtInr(paidSum)}</td><td class="tnum">${fmtInr(outSum)}</td><td class="tnum">${vDisps}</td><td>${vDisps === 0 ? '<span class="badge ok">Healthy</span>' : '<span class="badge warn">Needs Review</span>'}</td></tr>`;
            }).join('')}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

/* ---------- 9. Integrations (WhatsApp Separate Channel + SIE Health) ---------- */
function renderIntegrationsPage(host) {
  const vendors = state.records.vendors || [];
  const sie = (state.health && state.health.sie) || {};
  host.innerHTML = `
    <div class="page-header">
      <div><h1>Integrations &amp; External Channels</h1><p>Manage external messaging webhooks and inference engines separately from core operations.</p></div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <div><div class="card-title">WhatsApp Business Cloud API</div><div class="card-sub">External supplier messaging &amp; document intake channel</div></div>
          <span class="badge warn">Not Connected (Awaiting Credentials)</span>
        </div>
        <div style="font-size:12.5px; color:var(--text-secondary); margin-bottom:12px;">
          Live Meta WhatsApp Business API credentials are not configured in this environment. The webhook endpoint below processes local/demo channel dispatches into the same LangGraph reconciliation backend.
        </div>
        <div class="form-grid" style="grid-template-columns:1fr 1fr;">
          <div class="field"><label>Webhook Ingestion Endpoint</label><input type="text" readonly value="/api/chats/<vendor_id>/send" /></div>
          <div class="field"><label>Connection State</label><input type="text" readonly value="Disconnected · Sandbox Channel Active" /></div>
          <div class="field"><label>Last Sync Check</label><input type="text" readonly value="${new Date().toLocaleDateString()}" /></div>
          <div class="field"><label>Document Intake</label><input type="text" readonly value="Audio, Images, PDF via SIE / OCR" /></div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div><div class="card-title">Inference &amp; Document Intelligence Engine</div><div class="card-sub">Superlinked SIE · LangGraph · RapidOCR</div></div>
          ${sie.reachable ? '<span class="badge ok">Connected</span>' : '<span class="badge warn">Local Fallback Mode</span>'}
        </div>
        <div style="font-size:12.5px;display:flex;flex-direction:column;gap:6px;">
          <div><strong>Endpoint:</strong> <code>${esc(sie.endpoint || 'Not configured')}</code></div>
          <div><strong>Orchestrator:</strong> ${esc((state.health && state.health.orchestrator) || 'LangGraph StateGraph')}</div>
          <div><strong>OCR Engine:</strong> ${esc((state.health && state.health.ocr_engine) || 'RapidOCR')}</div>
          <div><strong>Models:</strong> ${esc(Object.values(sie.models || {}).join(', ') || 'Offline heuristics')}</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div><div class="card-title">External Channel Ingestion Tester (WhatsApp Webhook Sandbox)</div><div class="card-sub">Test incoming Tamil/English audio notes, handwritten delivery slips, or vendor replies into the transaction pipeline</div></div>
        <select style="width:auto;" onchange="loadSandboxChat(this.value)">
          ${vendors.map(v => `<option value="${esc(v.id)}" ${v.id === state.sandboxVendorId ? 'selected' : ''}>${esc(v.name)}</option>`).join('')}
        </select>
      </div>
      <div id="sandbox-thread" style="max-height:240px;overflow-y:auto;border:1px solid var(--border);border-radius:8px;padding:10px;background:var(--bg-canvas);margin-bottom:10px;font-size:12.5px;">
        Loading channel history...
      </div>
      <form onsubmit="sendSandboxDispatch(event)" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
        <select id="sb_sender" style="width:130px;"><option value="shopkeeper">Shopkeeper</option><option value="vendor_contact">Vendor</option></select>
        <select id="sb_fmt" style="width:95px;"><option value="text">Text</option><option value="audio">Audio</option><option value="image">Image</option><option value="pdf">PDF</option></select>
        <input type="text" id="sb_text" placeholder="Message body (optional if attaching sample/file)..." style="flex:1;min-width:180px;" />
        <select id="sb_sample" style="width:165px;">
          <option value="">Attach neutral fixture...</option>
          ${state.fixtures.map(fx => `<option value="${esc(fx.filename)}">${esc(fx.filename)} (${esc(fx.format)})</option>`).join('')}
        </select>
        <input type="file" id="sb_file" style="width:170px;" />
        <button class="btn btn-secondary" type="button" id="rec-btn" onclick="toggleRecording()">Record Voice</button>
        <button class="btn btn-primary" type="submit">Dispatch to Pipeline</button>
      </form>
      <div id="rec-status" style="display:none;margin-top:6px;font-size:12px;color:var(--ai);"></div>
    </div>
  `;
  if (state.sandboxVendorId) loadSandboxChat(state.sandboxVendorId);
}

async function loadSandboxChat(vendorId) {
  state.sandboxVendorId = vendorId;
  const res = await fetch(`/api/chats/${encodeURIComponent(vendorId)}`).then(r => r.json()).catch(() => ({ messages: [] }));
  const box = document.getElementById('sandbox-thread');
  if (!box) return;
  const msgs = res.messages || [];
  box.innerHTML = msgs.length ? msgs.map(m => `
    <div style="padding:6px 8px;border-bottom:1px solid var(--border);">
      <strong>${esc(m.sender_type)}</strong> · <span class="badge">${esc(m.message_type)}</span>
      <span style="color:var(--text-secondary);margin-left:6px;">${esc(m.body)}</span>
      ${m.attachment_path ? `<span style="font-size:11px;color:var(--brand);margin-left:6px;">[${esc(String(m.attachment_path).split(/[/\\]/).pop())}]</span>` : ''}
    </div>
  `).join('') : '<div style="color:var(--text-muted);">No channel messages ingested for this vendor yet.</div>';
}

let mediaRecorder = null, recordedChunks = [], recordedBlob = null, recStartTime = 0;
async function toggleRecording() {
  const btn = document.getElementById('rec-btn');
  const statusEl = document.getElementById('rec-status');
  if (mediaRecorder && mediaRecorder.state === 'recording') {
    mediaRecorder.stop();
    btn.textContent = 'Record Voice';
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    recordedChunks = [];
    recordedBlob = null;
    mediaRecorder = new MediaRecorder(stream);
    recStartTime = Date.now();
    mediaRecorder.ondataavailable = e => { if (e.data.size > 0) recordedChunks.push(e.data); };
    mediaRecorder.onstop = () => {
      stream.getTracks().forEach(t => t.stop());
      const secs = Math.max(1, Math.round((Date.now() - recStartTime) / 1000));
      recordedBlob = new Blob(recordedChunks, { type: mediaRecorder.mimeType || 'audio/webm' });
      document.getElementById('sb_fmt').value = 'audio';
      statusEl.style.display = 'block';
      statusEl.textContent = `Voice note captured (${secs}s) — click "Dispatch to Pipeline" to transcribe.`;
    };
    mediaRecorder.start();
    btn.textContent = 'Stop Recording';
    statusEl.style.display = 'block';
    statusEl.textContent = 'Recording microphone audio...';
  } catch (err) {
    alert('Microphone access unavailable: ' + err.message);
  }
}

async function sendSandboxDispatch(ev) {
  ev.preventDefault();
  if (!state.sandboxVendorId) return;
  const fd = new FormData();
  fd.append('sender_type', document.getElementById('sb_sender').value);
  fd.append('input_format', document.getElementById('sb_fmt').value);
  fd.append('raw_input', document.getElementById('sb_text').value);
  const sample = document.getElementById('sb_sample').value;
  if (sample) fd.append('sample_file', sample);
  const file = document.getElementById('sb_file').files[0];
  if (file) fd.append('file', file);
  else if (recordedBlob) fd.append('file', recordedBlob, 'live_voice_note.webm');

  const res = await fetch(`/api/chats/${state.sandboxVendorId}/send`, { method: 'POST', body: fd }).then(r => r.json());
  recordedBlob = null;
  document.getElementById('rec-status').style.display = 'none';
  await loadAllData();
  if (res && res.id) state.selectedDisputeId = res.id;
}

/* ---------- 10. Settings ---------- */
function renderSettingsPage(host) {
  const shop = state.records.shop || {};
  host.innerHTML = `
    <div class="page-header">
      <div><h1>Account &amp; System Settings</h1><p>Configure business profile, SKU catalog aliases, and workspace sample data.</p></div>
    </div>
    <div class="grid-2">
      <div class="card">
        <div class="card-title" style="margin-bottom:10px;">Business Profile</div>
        <form onsubmit="saveShopProfile(event)" class="form-grid" style="grid-template-columns:1fr 1fr;">
          <div class="field"><label>Business Name</label><input type="text" id="sp_name" value="${esc(shop.shop_name || '')}" required /></div>
          <div class="field"><label>Owner Name</label><input type="text" id="sp_owner" value="${esc(shop.owner_name || '')}" required /></div>
          <div class="field"><label>Default Language</label><select id="sp_lang"><option value="en" ${shop.preferred_language === 'en' ? 'selected' : ''}>English</option><option value="ta" ${shop.preferred_language === 'ta' ? 'selected' : ''}>Tamil</option></select></div>
          <div style="grid-column:1 / -1;"><button class="btn btn-primary" type="submit">Save Profile</button></div>
        </form>
      </div>
      <div class="card">
        <div class="card-title" style="margin-bottom:10px;">Add Product SKU &amp; Aliases</div>
        <form onsubmit="createProductSubmit(event)" class="form-grid" style="grid-template-columns:1fr 1fr;">
          <div class="field"><label>Canonical Product Name</label><input type="text" id="np_name" placeholder="e.g. Sunfeast YiPPee!" required /></div>
          <div class="field"><label>Unit Price (₹)</label><input type="number" step="0.01" id="np_price" value="120" required /></div>
          <div class="field" style="grid-column:1 / -1;"><label>Aliases (comma-separated, EN/Tamil)</label><input type="text" id="np_aliases" placeholder="yippee noodles, யிப்பி" /></div>
          <div style="grid-column:1 / -1;"><button class="btn btn-secondary" type="submit">Save Product</button></div>
        </form>
      </div>
    </div>
    <div class="card">
      <div class="card-title" style="margin-bottom:8px;">Dataset Controls</div>
      <p style="font-size:12.5px;color:var(--text-secondary);margin-top:0;">Run automated sample workflows or reset the local SQLite database cleanly.</p>
      <div style="display:flex;gap:8px;flex-wrap:wrap;">
        <button class="btn btn-secondary btn-sm" onclick="triggerSampleWorkflow(1)">Case 1: Live Tamil Voice Note</button>
        <button class="btn btn-secondary btn-sm" onclick="triggerSampleWorkflow(2)">Case 2: Misspelled SKU</button>
        <button class="btn btn-secondary btn-sm" onclick="triggerSampleWorkflow(3)">Case 3: Duplicate Payment</button>
        <button class="btn btn-secondary btn-sm" onclick="triggerSampleWorkflow(4)">Case 4: Unreadable Slip</button>
        <button class="btn btn-secondary btn-sm" onclick="triggerSampleWorkflow(5)">Case 5: Supplier Conflict</button>
        <button class="btn btn-danger btn-sm" onclick="resetDatabaseState()">Reset Workspace Data</button>
      </div>
    </div>
  `;
}

/* ---------- Floating AI Assistant (Core Feature §5, §6, §7, §8) ---------- */
function openAiPanel() {
  state.ai.open = true;
  state.ai.minimized = false;
  const p = document.getElementById('ai-panel');
  p.classList.add('open');
  p.classList.remove('minimized');
  document.getElementById('ai-launcher').style.display = 'none';
  if (!state.ai.messages.length) {
    state.ai.messages.push({
      role: 'assistant',
      mode: 'business',
      isGreeting: true,
      time: nowTimeStr(),
      answer: 'Hello! I am **TrustFlow AI Copilot**.\n\nAsk about your orders, invoices, payments, or discrepancies — attach a receipt, handwritten slip, or Tamil/English voice note — or ask general B2B accounting questions. I will automatically use the right context.',
      suggested_actions: [
        { label: 'Summarize Workspace', type: 'prompt', prompt: 'Give me an overview of my open payments and disputes.' },
        { label: 'Challenge an AI Decision', type: 'prompt', prompt: 'Your system says everything is correct, but the supplier delivered two damaged units. I cannot accept this.' },
      ],
    });
  }
  updateAiContextBar();
  renderAiMessages();
  renderAiQuickBar();
  refreshIcons();
}

function closeAiPanel() {
  state.ai.open = false;
  document.getElementById('ai-panel').classList.remove('open');
  document.getElementById('ai-launcher').style.display = 'inline-flex';
}

function toggleAiMinimize() {
  state.ai.minimized = !state.ai.minimized;
  document.getElementById('ai-panel').classList.toggle('minimized', state.ai.minimized);
}

function toggleAiExpand() {
  state.ai.expanded = !state.ai.expanded;
  state.ai.minimized = false;
  const p = document.getElementById('ai-panel');
  p.classList.remove('minimized');
  p.classList.toggle('expanded', state.ai.expanded);
}

function setAiMode(mode) {
  state.ai.mode = mode || 'auto';
  updateAiContextBar();
  renderAiQuickBar();
}

function setAiContext(ctx) {
  state.ai.context = ctx;
  updateAiContextBar();
}

function clearAiContext() {
  state.ai.context = null;
  updateAiContextBar();
}

function updateAiContextBar() {
  const bar = document.getElementById('ai-context-bar');
  const lbl = document.getElementById('ai-context-label');
  if (state.ai.context && state.ai.context.label) {
    bar.style.display = 'flex';
    lbl.textContent = `Context: ${state.ai.context.label}`;
  } else {
    bar.style.display = 'none';
  }
}

function populateAiSampleSelect() {
  const sel = document.getElementById('ai-sample-select');
  if (!sel) return;
  sel.innerHTML = '<option value="">Sample doc...</option>' + state.fixtures.map(f => `<option value="${esc(f.filename)}">${esc(f.filename)}</option>`).join('');
}

function handleAiFileSelected(inp) {
  if (inp.files && inp.files[0]) {
    state.ai.attachedFile = inp.files[0];
    state.ai.attachedSample = '';
    document.getElementById('ai-sample-select').value = '';
    document.getElementById('ai-attach-preview').style.display = 'flex';
    document.getElementById('ai-attach-name').textContent = `Attached: ${inp.files[0].name}`;
  }
}

function handleAiSampleSelected(sel) {
  if (sel.value) {
    state.ai.attachedSample = sel.value;
    state.ai.attachedFile = null;
    document.getElementById('ai-file-input').value = '';
    document.getElementById('ai-attach-preview').style.display = 'flex';
    document.getElementById('ai-attach-name').textContent = `Sample attached: ${sel.value}`;
  }
}

function clearAiAttachment() {
  state.ai.attachedFile = null;
  state.ai.attachedSample = '';
  document.getElementById('ai-file-input').value = '';
  document.getElementById('ai-sample-select').value = '';
  document.getElementById('ai-attach-preview').style.display = 'none';
}

function askAiWithContext(ctx, autoPrompt = null) {
  setAiMode('auto');
  setAiContext(ctx);
  openAiPanel();
  if (autoPrompt) {
    document.getElementById('ai-input').value = autoPrompt;
    sendAiMessage(null);
  }
}

function renderAiQuickBar() {
  const bar = document.getElementById('ai-quick-bar');
  const chips = [
    'Why is this invoice showing as paid/outstanding?',
    'Your system says everything is correct, but 2 units were damaged.',
    'Show outstanding payments to ABC Distributors.',
    'Explain three-way matching.',
    'What is a credit note?',
  ];
  bar.innerHTML = chips.map(c => `<button type="button" class="ai-quick-chip" onclick="document.getElementById('ai-input').value='${esc(c)}'; sendAiMessage(null);">${esc(c)}</button>`).join('');
}

async function sendAiMessage(ev, extra = {}) {
  if (ev) ev.preventDefault();
  const inp = document.getElementById('ai-input');
  const msg = (extra.overrideMessage !== undefined ? extra.overrideMessage : inp.value).trim();
  if (!msg && !state.ai.attachedFile && !state.ai.attachedSample) return;

  state.ai.messages.push({
    role: 'user',
    mode: state.ai.mode,
    time: nowTimeStr(),
    text: msg || `[Attached ${state.ai.attachedFile ? state.ai.attachedFile.name : state.ai.attachedSample}]`,
  });
  if (extra.overrideMessage === undefined) inp.value = '';
  state.ai.loading = true;
  renderAiMessages();

  try {
    const fd = new FormData();
    fd.append('message', msg);
    fd.append('mode', state.ai.mode);
    fd.append('language', state.uiLang);
    fd.append('context', JSON.stringify(state.ai.context || {}));
    if (extra.action_hint) fd.append('action_hint', extra.action_hint);
    if (extra.confirm_challenge) fd.append('confirm_challenge', 'true');
    if (state.ai.attachedFile) fd.append('file', state.ai.attachedFile);
    else if (state.ai.attachedSample) fd.append('sample_file', state.ai.attachedSample);

    clearAiAttachment();
    const res = await fetch('/api/assistant/chat', { method: 'POST', body: fd }).then(r => r.json());
    state.ai.messages.push({
      role: 'assistant',
      mode: res.mode || state.ai.mode,
      time: nowTimeStr(),
      answer: res.answer || 'No response received.',
      challenge_card: res.challenge_card || null,
      suggested_actions: res.suggested_actions || [],
      intent: res.intent,
    });
    if (res.dispute) {
      await loadAllData();
    }
  } catch (err) {
    state.ai.messages.push({
      role: 'assistant',
      mode: state.ai.mode,
      time: nowTimeStr(),
      answer: `Error contacting assistant service: ${err.message}`,
    });
  } finally {
    state.ai.loading = false;
    renderAiMessages();
  }
}

function renderAiMessages() {
  const host = document.getElementById('ai-messages');
  host.innerHTML = state.ai.messages.map((m, idx) => {
    if (m.role === 'user') {
      return `
        <div class="ai-msg user">
          <div class="ai-msg-meta"><span>You</span><span>${esc(m.time)}</span></div>
          <div class="ai-bubble">${esc(m.text)}</div>
        </div>
      `;
    }
    const modeTag = m.isGreeting ? '<span class="badge ai">AI Copilot</span>' : (m.mode === 'general' ? '<span class="badge">General Advisory</span>' : '<span class="badge ai">Business Context</span>');
    let challengeHtml = '';
    if (m.challenge_card) {
      const cc = m.challenge_card;
      challengeHtml = `
        <div class="challenge-box">
          <div class="challenge-row"><span class="challenge-label">Previous AI / Ledger Conclusion</span>${esc(cc.previous_conclusion)}</div>
          <div class="challenge-row"><span class="challenge-label">New Shopkeeper Statement</span>${esc(cc.shopkeeper_statement)}</div>
          <div class="challenge-row"><span class="challenge-label">Evidence Available</span>${(cc.evidence_available || []).map(e => `&bull; ${esc(e)}`).join('<br>')}</div>
          <div class="challenge-row"><span class="challenge-label">Updated Investigation Findings</span>${esc(cc.updated_findings)}</div>
          <div class="challenge-row"><span class="challenge-label">Recommended Resolution (Requires Human Approval)</span><strong>${esc(cc.recommended_resolution)}</strong></div>
        </div>
      `;
    }
    const actionsHtml = (m.suggested_actions || []).length
      ? `<div class="ai-actions-row">${m.suggested_actions.map((a, ai) => `<button type="button" class="ai-action-chip" onclick="executeAiAction(${idx}, ${ai})">${esc(a.label)}</button>`).join('')}</div>`
      : '';
    const feedbackHtml = (!m.isGreeting && m.mode === 'business')
      ? `<div class="ai-feedback-row">
          <button type="button" class="ai-fb-btn" onclick="triggerAiFeedback('challenge', 'This answer is incorrect — please re-examine this transaction.')">This answer is incorrect</button>
          <button type="button" class="ai-fb-btn" onclick="triggerAiFeedback('missing_info', 'Missing information: physical delivery / condition differs from documents.')">Missing information</button>
          <button type="button" class="ai-fb-btn" onclick="triggerAiFeedback('report_discrepancy', 'Report a discrepancy on this transaction.')">Report a discrepancy</button>
          <button type="button" class="ai-fb-btn" onclick="document.getElementById('ai-file-input').click()">Provide evidence</button>
          <button type="button" class="ai-fb-btn" onclick="triggerAiFeedback('reinvestigate', 'Reinvestigate this transaction using updated context.')">Reinvestigate</button>
        </div>`
      : '';

    return `
      <div class="ai-msg assistant">
        <div class="ai-msg-meta">${modeTag}<span>${esc(m.time)}</span></div>
        <div class="ai-bubble">${formatSimpleMarkdown(m.answer)}${challengeHtml}${actionsHtml}${feedbackHtml}</div>
      </div>
    `;
  }).join('') + (state.ai.loading ? '<div class="ai-msg assistant"><div class="ai-bubble" style="color:var(--text-muted);">Analyzing records &amp; reasoning...</div></div>' : '');
  host.scrollTop = host.scrollHeight;
}

function triggerAiFeedback(hint, text) {
  sendAiMessage(null, { overrideMessage: text, action_hint: hint });
}

function executeAiAction(msgIdx, actionIdx) {
  const m = state.ai.messages[msgIdx];
  const a = m && m.suggested_actions && m.suggested_actions[actionIdx];
  if (!a) return;
  if (a.type === 'switch_mode') setAiMode(a.mode);
  else if (a.type === 'navigate') navigate(a.page, a);
  else if (a.type === 'open_transaction') openTransaction(a.invoice_number);
  else if (a.type === 'open_dispute') openDisputeDetail(a.dispute_id);
  else if (a.type === 'open_vendor') openVendor(a.vendor_id);
  else if (a.type === 'open_dispute_modal') openChallengeModal(a.invoice_number || '', a.vendor_id || '');
  else if (a.type === 'trigger_attach') document.getElementById('ai-file-input').click();
  else if (a.type === 'prompt') {
    document.getElementById('ai-input').value = a.prompt;
    sendAiMessage(null);
  } else if (a.type === 'confirm_challenge') {
    sendAiMessage(null, { overrideMessage: a.message || 'Confirm reinvestigation and open dispute.', action_hint: 'reinvestigate', confirm_challenge: true });
  } else if (a.type === 'draft_message') {
    const d = state.disputes.find(x => x.id === a.dispute_id);
    const txt = (d && (d.supplier_message || d.buyer_message)) || 'Hello, regarding our recent invoice, could you please review and confirm?';
    openSendVendorMessageModal({
      vendorId: (d && d.vendor_id) || a.vendor_id || '',
      contactId: (d && d.contact_id) || a.contact_id || '',
      disputeId: a.dispute_id || '',
      invoiceNumber: (d && d.invoice_number) || a.invoice_number || '',
      draftText: txt,
    });
  } else if (a.type === 'send_vendor_message') {
    openSendVendorMessageModal({
      vendorId: a.vendor_id || '',
      contactId: a.contact_id || '',
      disputeId: a.dispute_id || '',
      invoiceNumber: a.invoice_number || '',
      draftText: a.invoice_number ? `Hello, regarding invoice ${a.invoice_number}, please review our transaction update and confirm.` : '',
    });
  }
}

/* ---------- Modals & Mutations (Calling Real Backend APIs) ---------- */
function openModal(html) {
  document.getElementById('modal-card').innerHTML = html;
  document.getElementById('modal-backdrop').classList.add('open');
}
function closeModal() {
  document.getElementById('modal-backdrop').classList.remove('open');
}

async function sendDisputeVendorMessage(disputeId, vendorId, contactId) {
  const txtEl = document.getElementById(`disp_msg_${disputeId}`);
  const stEl = document.getElementById(`disp_msg_status_${disputeId}`);
  const message = (txtEl && txtEl.value || '').trim();
  if (!message) return;
  const res = await fetch('/api/messages/mock-send', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ vendor_id: vendorId, contact_id: contactId || undefined, dispute_id: disputeId, message }),
  }).then(r => r.json());
  if (stEl && res.mock_receipt) {
    stEl.textContent = `Sent (Mock API · ${res.mock_receipt.message_id}) to ${res.recipient_name} (${res.recipient_phone})`;
  }
}

function openSendVendorMessageModal({ vendorId = '', contactId = '', disputeId = '', invoiceNumber = '', draftText = '' } = {}) {
  const vendors = state.records.vendors || [];
  const chosenVendor = vendors.find(v => v.id === vendorId) || vendors[0] || null;
  const contacts = chosenVendor ? (chosenVendor.contacts || []) : [];
  const chosenContact = contacts.find(c => c.id === contactId) || contacts[0] || null;

  openModal(`
    <h2 style="margin:0 0 6px;font-size:16px;">Send Message to Vendor (Mock API)</h2>
    <p style="margin:0 0 12px;font-size:12px;color:var(--text-secondary);">Simulated dispatch using stored vendor phone numbers (no external WhatsApp/SMS API call).</p>
    <form onsubmit="submitMockVendorMessage(event)" class="form-grid" style="grid-template-columns:1fr;">
      <div class="field">
        <label>Vendor</label>
        <select id="sm_vendor" onchange="updateMockContactDropdown(this.value)">
          ${vendors.map(v => `<option value="${esc(v.id)}" ${chosenVendor && v.id === chosenVendor.id ? 'selected' : ''}>${esc(v.name)}</option>`).join('')}
        </select>
      </div>
      <div class="field">
        <label>Recipient Contact &amp; Phone Number</label>
        <select id="sm_contact">
          ${contacts.map(c => `<option value="${esc(c.id)}" ${chosenContact && c.id === chosenContact.id ? 'selected' : ''}>${esc(c.contact_name)} (${esc(c.role)}) · ${esc(c.phone)}</option>`).join('')}
        </select>
      </div>
      <div class="field">
        <label>Message</label>
        <textarea id="sm_body" rows="4" required placeholder="Type or edit message to vendor...">${esc(draftText || (invoiceNumber ? `Hello, regarding ${invoiceNumber}, please review and confirm.` : ''))}</textarea>
      </div>
      <input type="hidden" id="sm_dispute" value="${esc(disputeId)}" />
      <div id="sm_status" style="display:none;padding:8px 10px;border-radius:6px;background:var(--ok-bg);color:var(--ok);font-size:12px;font-weight:600;"></div>
      <div style="display:flex;justify-content:flex-end;gap:8px;">
        <button class="btn btn-secondary" type="button" onclick="closeModal()">Close</button>
        <button class="btn btn-primary" type="submit"><i data-lucide="send" width="14" height="14"></i> Send Message</button>
      </div>
    </form>
  `);
  refreshIcons();
}

function updateMockContactDropdown(vendorId) {
  const v = (state.records.vendors || []).find(x => x.id === vendorId);
  const sel = document.getElementById('sm_contact');
  if (!sel || !v) return;
  sel.innerHTML = (v.contacts || []).map(c => `<option value="${esc(c.id)}">${esc(c.contact_name)} (${esc(c.role)}) · ${esc(c.phone)}</option>`).join('');
}

async function submitMockVendorMessage(ev) {
  ev.preventDefault();
  const vendorId = document.getElementById('sm_vendor').value;
  const contactId = document.getElementById('sm_contact').value;
  const disputeId = document.getElementById('sm_dispute').value;
  const message = document.getElementById('sm_body').value;
  const res = await fetch('/api/messages/mock-send', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ vendor_id: vendorId, contact_id: contactId, dispute_id: disputeId || undefined, message }),
  }).then(r => r.json());
  const st = document.getElementById('sm_status');
  if (st && res.mock_receipt) {
    st.style.display = 'block';
    st.textContent = `Message sent via Mock API (${res.mock_receipt.message_id}) to ${res.recipient_name} (${res.recipient_phone}).`;
  }
  if (state.ai.open) {
    state.ai.messages.push({
      role: 'assistant',
      mode: 'business',
      isGreeting: true,
      time: nowTimeStr(),
      answer: `**Message Sent (Mock API)**\nTo: **${res.recipient_name}** (${res.recipient_phone})\nRef: \`${res.mock_receipt ? res.mock_receipt.message_id : 'WA-MOCK'}\`\n\n"${message}"`,
    });
    renderAiMessages();
  }
}

function openNewPoModal() {
  const vendors = state.records.vendors || [];
  const prods = state.records.products || [];
  openModal(`
    <h2 style="margin:0 0 12px;font-size:16px;">Record New PO &amp; Supplier Invoice</h2>
    <form onsubmit="submitNewPo(event)" class="form-grid" style="grid-template-columns:1fr 1fr;">
      <div class="field"><label>Vendor</label><select id="m_vendor">${vendors.map(v => `<option value="${esc(v.id)}">${esc(v.name)}</option>`).join('')}</select></div>
      <div class="field"><label>Product SKU</label><select id="m_sku">${prods.map(p => `<option value="${esc(p.sku)}">${esc(p.sku)} · ${esc(p.canonical_name)}</option>`).join('')}</select></div>
      <div class="field"><label>Invoice Number (optional)</label><input type="text" id="m_inv" placeholder="INV-1035" /></div>
      <div class="field"><label>Quantity</label><input type="number" id="m_qty" value="10" min="1" required /></div>
      <div class="field"><label>Agreed Unit Price (₹)</label><input type="number" step="0.01" id="m_price" value="120" required /></div>
      <div style="grid-column:1/-1;display:flex;justify-content:flex-end;gap:8px;margin-top:8px;">
        <button class="btn btn-secondary" type="button" onclick="closeModal()">Cancel</button>
        <button class="btn btn-primary" type="submit">Create Transaction</button>
      </div>
    </form>
  `);
}

async function submitNewPo(ev) {
  ev.preventDefault();
  await fetch('/api/transactions', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      vendor_id: document.getElementById('m_vendor').value,
      product_sku: document.getElementById('m_sku').value,
      invoice_number: document.getElementById('m_inv').value || undefined,
      qty: document.getElementById('m_qty').value,
      unit_price_inr: document.getElementById('m_price').value,
    }),
  });
  closeModal();
  await loadAllData();
}

function openChallengeModal(invoiceNumber, vendorId) {
  const vendors = state.records.vendors || [];
  openModal(`
    <h2 style="margin:0 0 8px;font-size:16px;">Report Discrepancy / Challenge Record</h2>
    <p style="margin:0 0 12px;font-size:12.5px;color:var(--text-secondary);">Creates a formal investigation without overwriting existing approved ledger entries.</p>
    <form onsubmit="submitChallengeDispute(event)" class="form-grid" style="grid-template-columns:1fr;">
      <div class="field"><label>Vendor</label><select id="cd_vendor">${vendors.map(v => `<option value="${esc(v.id)}" ${v.id === vendorId ? 'selected' : ''}>${esc(v.name)}</option>`).join('')}</select></div>
      <div class="field"><label>Invoice / Statement Details</label><textarea id="cd_text" rows="3" required placeholder="Describe what arrived damaged, short, or wrong...">${invoiceNumber ? `Regarding ${invoiceNumber}: ` : ''}</textarea></div>
      <div class="field"><label>Attach Supporting Photo / Slip / Voice Note (Optional)</label><input type="file" id="cd_file" /></div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
        <button class="btn btn-secondary" type="button" onclick="closeModal()">Cancel</button>
        <button class="btn btn-primary" type="submit">Submit for Investigation</button>
      </div>
    </form>
  `);
}

async function submitChallengeDispute(ev) {
  ev.preventDefault();
  const fd = new FormData();
  fd.append('vendor_id', document.getElementById('cd_vendor').value);
  fd.append('raw_input', document.getElementById('cd_text').value);
  fd.append('submitted_by', 'buyer');
  const file = document.getElementById('cd_file').files[0];
  if (file) {
    fd.append('file', file);
    const ext = file.name.split('.').pop().toLowerCase();
    fd.append('input_format', ext === 'pdf' ? 'pdf' : (['wav','m4a','mp3','ogg','webm'].includes(ext) ? 'audio' : 'image'));
  } else {
    fd.append('input_format', 'text');
  }
  const created = await fetch('/api/disputes/submit', { method: 'POST', body: fd }).then(r => r.json());
  closeModal();
  await loadAllData();
  if (created && created.id) openDisputeDetail(created.id);
}

function openAddVendorModal() {
  openModal(`
    <h2 style="margin:0 0 12px;font-size:16px;">Add New Vendor</h2>
    <form onsubmit="submitNewVendor(event)" class="form-grid" style="grid-template-columns:1fr 1fr;">
      <div class="field"><label>Vendor Name</label><input type="text" id="nv_name" required placeholder="Lakshmi Super Mart" /></div>
      <div class="field"><label>Category</label><input type="text" id="nv_cat" value="Wholesale FMCG" /></div>
      <div class="field"><label>Primary Contact</label><input type="text" id="nv_cname" required placeholder="Ramesh" /></div>
      <div class="field"><label>Role</label><select id="nv_role"><option value="supply">Supply</option><option value="accounts">Accounts</option><option value="sales">Sales</option></select></div>
      <div class="field"><label>Language</label><select id="nv_lang"><option value="en">English</option><option value="ta">Tamil</option></select></div>
      <div class="field"><label>Phone</label><input type="text" id="nv_phone" value="" placeholder="+91-XXXXX-XXXXX" /></div>
      <div style="grid-column:1/-1;display:flex;justify-content:flex-end;gap:8px;">
        <button class="btn btn-secondary" type="button" onclick="closeModal()">Cancel</button>
        <button class="btn btn-primary" type="submit">Create Vendor</button>
      </div>
    </form>
  `);
}

async function submitNewVendor(ev) {
  ev.preventDefault();
  const created = await fetch('/api/vendors', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      name: document.getElementById('nv_name').value,
      category: document.getElementById('nv_cat').value,
      contact_name: document.getElementById('nv_cname').value,
      role: document.getElementById('nv_role').value,
      default_language: document.getElementById('nv_lang').value,
      phone: document.getElementById('nv_phone').value,
    }),
  }).then(r => r.json());
  closeModal();
  if (created && created.id) state.selectedVendorId = created.id;
  await loadAllData();
}

function openAllocateModal(paymentId, amount) {
  const invs = state.records.invoices || [];
  openModal(`
    <h2 style="margin:0 0 10px;font-size:16px;">Allocate ${esc(paymentId)} (${fmtInr(amount)})</h2>
    <form onsubmit="submitPaymentAllocation(event, '${esc(paymentId)}')" class="form-grid" style="grid-template-columns:1fr 1fr;">
      <div class="field"><label>Target Invoice</label><select id="al_inv">${invs.map(i => `<option value="${esc(i.invoice_number)}">${esc(i.invoice_number)} (${fmtInr(i.total_amount_inr)})</option>`).join('')}</select></div>
      <div class="field"><label>Allocate Amount (₹)</label><input type="number" step="0.01" id="al_amt" value="${amount}" required /></div>
      <div style="grid-column:1/-1;display:flex;justify-content:flex-end;gap:8px;">
        <button class="btn btn-secondary" type="button" onclick="closeModal()">Cancel</button>
        <button class="btn btn-primary" type="submit">Confirm Allocation</button>
      </div>
    </form>
  `);
}

async function submitPaymentAllocation(ev, paymentId) {
  ev.preventDefault();
  await fetch('/api/payments/allocate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ payment_id: paymentId, allocations: [{ invoice_number: document.getElementById('al_inv').value, amount_inr: Number(document.getElementById('al_amt').value) }] }),
  });
  closeModal();
  await loadAllData();
}

async function approveDispute(disputeId, decision, chosenAction = null) {
  await fetch(`/api/disputes/${disputeId}/approve`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decision, approver_name: (state.records.shop || {}).owner_name || 'Karthik (Shopkeeper)', chosen_action_type: chosenAction }),
  });
  await loadAllData();
}

async function submitCounterEvidence(ev, disputeId) {
  ev.preventDefault();
  const fd = new FormData();
  fd.append('submitted_by', 'buyer');
  fd.append('raw_input', document.getElementById(`ev_text_${disputeId}`).value);
  const file = document.getElementById(`ev_file_${disputeId}`).files[0];
  if (file) {
    fd.append('file', file);
    const ext = file.name.split('.').pop().toLowerCase();
    fd.append('input_format', ext === 'pdf' ? 'pdf' : (['wav','m4a','mp3','ogg','webm'].includes(ext) ? 'audio' : 'image'));
  } else {
    fd.append('input_format', 'text');
  }
  await fetch(`/api/disputes/${disputeId}/evidence`, { method: 'POST', body: fd });
  await loadAllData();
}

async function addVendorContactSubmit(ev, vendorId) {
  ev.preventDefault();
  await fetch(`/api/vendors/${vendorId}/contacts`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      contact_name: document.getElementById('vc_name').value,
      role: document.getElementById('vc_role').value,
      phone: document.getElementById('vc_phone').value || '+91-90000-00000',
    }),
  });
  await loadAllData();
}

async function uploadPaymentReceipt(ev) {
  ev.preventDefault();
  const fd = new FormData();
  const sample = document.getElementById('pr_sample').value;
  const file = document.getElementById('pr_file').files[0];
  if (sample) fd.append('sample_file', sample);
  if (file) fd.append('file', file);
  const inv = document.getElementById('pr_inv').value.trim();
  if (inv) fd.append('invoice_number', inv);
  const data = await fetch('/api/payments/upload-receipt', { method: 'POST', body: fd }).then(r => r.json());
  const box = document.getElementById('pr_result');
  box.style.display = 'block';
  box.textContent = JSON.stringify(data, null, 2);
  await loadAllData();
}

async function uploadBankStatement(ev) {
  ev.preventDefault();
  const fd = new FormData();
  const sample = document.getElementById('bs_sample').value;
  const file = document.getElementById('bs_file').files[0];
  if (sample) fd.append('sample_file', sample);
  if (file) fd.append('file', file);
  const data = await fetch('/api/payments/upload-statement', { method: 'POST', body: fd }).then(r => r.json());
  const box = document.getElementById('bs_result');
  box.style.display = 'block';
  box.textContent = JSON.stringify(data, null, 2);
  await loadAllData();
}

async function submitManualPayment(ev) {
  ev.preventDefault();
  await fetch('/api/payments/manual', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      vendor_id: document.getElementById('mp_vendor').value,
      amount_inr: document.getElementById('mp_amt').value,
      method: document.getElementById('mp_method').value,
      invoice_number: document.getElementById('mp_inv').value || undefined,
      utr_reference: document.getElementById('mp_utr').value || undefined,
    }),
  });
  ev.target.reset();
  await loadAllData();
}

async function confirmAlloc(allocId, decision) {
  await fetch(`/api/payments/allocations/${allocId}/confirm`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ decision, actor: (state.records.shop || {}).owner_name || 'Karthik (Shopkeeper)' }),
  });
  await loadAllData();
}

async function runReconcileNow() {
  await fetch('/api/payments/reconcile', { method: 'POST' });
  await loadAllData();
}

async function saveShopProfile(ev) {
  ev.preventDefault();
  await fetch('/api/shop', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      shop_name: document.getElementById('sp_name').value,
      owner_name: document.getElementById('sp_owner').value,
      preferred_language: document.getElementById('sp_lang').value,
    }),
  });
  await loadAllData();
}

async function createProductSubmit(ev) {
  ev.preventDefault();
  await fetch('/api/products', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      canonical_name: document.getElementById('np_name').value,
      unit_price_inr: document.getElementById('np_price').value,
      aliases: document.getElementById('np_aliases').value,
    }),
  });
  ev.target.reset();
  await loadAllData();
}

async function triggerSampleWorkflow(num) {
  const res = await fetch(`/api/demo/${num}`, { method: 'POST' }).then(r => r.json());
  await loadAllData();
  if (res && res.id) openDisputeDetail(res.id);
}

async function resetDatabaseState() {
  await fetch('/api/reset', { method: 'POST' });
  state.selectedDisputeId = null;
  state.selectedTxnInvoice = null;
  await loadAllData();
}

async function runProactiveScanNow() {
  await fetch('/api/intelligence/scan', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ trigger: 'manual' }),
  });
  await loadAllData();
}

async function promoteFindingToDispute(findingId) {
  const res = await fetch(`/api/intelligence/findings/${encodeURIComponent(findingId)}/create-dispute`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  }).then(r => r.json());
  await loadAllData();
  if (res && res.id) openDisputeDetail(res.id);
}

async function openFindingHistoryModal(findingId) {
  const f = await fetch(`/api/intelligence/findings/${encodeURIComponent(findingId)}`).then(r => r.json());
  openModal(`
    <h2 style="margin:0 0 8px;font-size:16px;">${esc(f.id)} · ${esc(f.title)}</h2>
    <p style="margin:0 0 12px;font-size:12.5px;color:var(--text-secondary);">${esc(f.priority_reason || f.description)}</p>
    <div style="font-size:12px;max-height:320px;overflow-y:auto;display:flex;flex-direction:column;gap:8px;">
      ${(f.history || []).map(h => `
        <div style="border:1px solid var(--border);border-radius:7px;padding:8px 10px;background:var(--bg-canvas);">
          <div style="display:flex;justify-content:space-between;"><strong>${esc(h.event_type)}</strong><span style="color:var(--text-muted);">${esc(fmtTime(h.created_at))} · ${esc(h.actor)}</span></div>
          <div style="margin-top:3px;">${esc(h.notes)}</div>
        </div>
      `).join('') || '<div style="color:var(--text-muted);">No history entries recorded.</div>'}
    </div>
    <div style="display:flex;justify-content:flex-end;margin-top:12px;"><button class="btn btn-secondary" onclick="closeModal()">Close</button></div>
  `);
}

function openAddFindingContextModal(findingId) {
  openModal(`
    <h2 style="margin:0 0 8px;font-size:16px;">Add Shopkeeper Context / Contradict Finding</h2>
    <p style="margin:0 0 12px;font-size:12.5px;color:var(--text-secondary);">Preserves original findings and audit history while flagging reassessment.</p>
    <form onsubmit="submitFindingContext(event, '${esc(findingId)}')" class="form-grid" style="grid-template-columns:1fr;">
      <div class="field"><label>Shopkeeper Note / Physical Reality</label><textarea id="fc_note" rows="3" required placeholder="e.g. Actually 2 packets arrived damaged; supplier promised replacement..."></textarea></div>
      <div class="field"><label>Supporting Photo / Slip (Optional)</label><input type="file" id="fc_file" /></div>
      <div style="display:flex;justify-content:flex-end;gap:8px;">
        <button class="btn btn-secondary" type="button" onclick="closeModal()">Cancel</button>
        <button class="btn btn-primary" type="submit">Save Context &amp; Reassess</button>
      </div>
    </form>
  `);
}

async function submitFindingContext(ev, findingId) {
  ev.preventDefault();
  const fd = new FormData();
  fd.append('note', document.getElementById('fc_note').value);
  fd.append('contradicts_previous', 'true');
  const file = document.getElementById('fc_file').files[0];
  if (file) fd.append('file', file);
  await fetch(`/api/intelligence/findings/${encodeURIComponent(findingId)}/context`, { method: 'POST', body: fd });
  closeModal();
  await loadAllData();
}

function openRecordSoModal() {
  const pos = state.records.purchase_orders || [];
  openModal(`
    <h2 style="margin:0 0 10px;font-size:16px;">Record Supplier Order Confirmation (SO)</h2>
    <form onsubmit="submitNewSo(event)" class="form-grid" style="grid-template-columns:1fr 1fr;">
      <div class="field"><label>Purchase Order</label><select id="so_po">${pos.map(p => `<option value="${esc(p.po_number)}">${esc(p.po_number)} · ${esc(p.raw_product_name)} (${p.ordered_qty} @ ₹${p.agreed_unit_price_inr})</option>`).join('')}</select></div>
      <div class="field"><label>Confirmation Status</label><select id="so_st"><option value="confirmed">Confirmed</option><option value="partial">Partial</option><option value="modified">Modified</option><option value="unconfirmed">Unconfirmed</option></select></div>
      <div class="field"><label>Confirmed Qty</label><input type="number" step="0.01" id="so_qty" required value="10" /></div>
      <div class="field"><label>Confirmed Unit Price (₹)</label><input type="number" step="0.01" id="so_price" required value="120" /></div>
      <div class="field" style="grid-column:1/-1;"><label>Delivery Terms / Notes</label><input type="text" id="so_notes" placeholder="e.g. Supplier revised rate or partial dispatch" /></div>
      <div style="grid-column:1/-1;display:flex;justify-content:flex-end;gap:8px;">
        <button class="btn btn-secondary" type="button" onclick="closeModal()">Cancel</button>
        <button class="btn btn-primary" type="submit">Save Confirmation</button>
      </div>
    </form>
  `);
}

async function submitNewSo(ev) {
  ev.preventDefault();
  await fetch('/api/sales-orders', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      po_number: document.getElementById('so_po').value,
      confirmation_status: document.getElementById('so_st').value,
      confirmed_qty: document.getElementById('so_qty').value,
      confirmed_unit_price_inr: document.getElementById('so_price').value,
      notes: document.getElementById('so_notes').value,
    }),
  });
  closeModal();
  await loadAllData();
}

async function recordSupplierResponseSubmit(ev, disputeId) {
  ev.preventDefault();
  await fetch(`/api/disputes/${encodeURIComponent(disputeId)}/supplier-response`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      supplier_response: document.getElementById(`sr_text_${disputeId}`).value,
      next_status: document.getElementById(`sr_next_${disputeId}`).value,
    }),
  });
  await loadAllData();
}

async function transitionDisputeSubmit(disputeId, status, followUpDays = null) {
  await fetch(`/api/disputes/${encodeURIComponent(disputeId)}/transition`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ status, follow_up_days: followUpDays }),
  });
  await loadAllData();
}

/* Boot */
loadAllData();
