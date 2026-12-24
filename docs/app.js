
/* GitHub Pages Static API Shim — activates automatically when /api backend is not running (e.g. github.io) */
(function () {
  const isStaticHost =
    location.hostname.endsWith('github.io') ||
    location.protocol === 'file:';
  if (!isStaticHost) return;

  let _dbPromise = null;
  function loadStaticDB() {
    if (!_dbPromise) {
      _dbPromise = fetch('./static_data.json').then(r => r.json()).then(d => {
        const key = 'uwp_static_' + d.site;
        const saved = localStorage.getItem(key);
        if (saved) {
          try { return Object.assign(d, JSON.parse(saved)); } catch {}
        }
        return d;
      });
    }
    return _dbPromise;
  }

  function saveState(d) {
    try {
      localStorage.setItem('uwp_static_' + d.site, JSON.stringify({
        orders: d.orders,
        reviews: d.reviews,
        gold_rate: d.gold_rate,
        user: d.user,
      }));
    } catch {}
  }

  function calcGoldPrice(p, rateRow) {
    const kMap = { 24: 1.0, 22: 22/24, 18: 18/24, 14: 14/24 };
    const r24 = Number(rateRow.rate_24k_per_gram || 88);
    const gramRate = r24 * (kMap[p.karat] || 0.75);
    const goldVal = gramRate * Number(p.weight_grams || 0);
    const making = p.making_charge_type === 'PERCENT'
      ? goldVal * (Number(p.making_charge_value || 0) / 100)
      : Number(p.making_charge_value || 0);
    const stone = Number(p.stone_price || 0);
    const sub = goldVal + making + stone;
    const margin = sub * (Number(rateRow.seller_margin_percent || 7) / 100);
    const preTax = sub + margin - Number(p.discount_amount || 0);
    const tax = preTax * (Number(rateRow.tax_percent || 9) / 100);
    const finalPrice = p.manual_price_override ? Number(p.manual_price_override) : (preTax + tax);
    return {
      gold_value: +goldVal.toFixed(2),
      making_charge: +making.toFixed(2),
      stone_price: +stone.toFixed(2),
      seller_margin: +margin.toFixed(2),
      tax_amount: +tax.toFixed(2),
      final_price: +finalPrice.toFixed(2),
      rate_24k_used: r24,
    };
  }

  const origFetch = window.fetch.bind(window);
  window.fetch = async function (input, opts = {}) {
    const urlStr = typeof input === 'string' ? input : (input && input.url) || '';
    if (!urlStr.startsWith('/api/')) return origFetch(input, opts);

    const db = await loadStaticDB();
    const u = new URL(urlStr, 'http://local.invalid');
    const path = u.pathname;
    const method = (opts.method || 'GET').toUpperCase();
    let body = {};
    if (opts.body && typeof opts.body === 'string') {
      try { body = JSON.parse(opts.body); } catch {}
    }

    const jsonRes = (obj, status = 200) =>
      new Response(JSON.stringify(obj), { status, headers: { 'Content-Type': 'application/json' } });

    // Auth endpoints
    if (path === '/api/auth/session') {
      return jsonRes({ authenticated: !!db.user, user: db.user || null });
    }
    if (path === '/api/auth/me') {
      return db.user ? jsonRes({ user: db.user }) : jsonRes({ detail: 'Not authenticated' }, 401);
    }
    if (path === '/api/auth/login') {
      const email = (body.email || '').toLowerCase();
      const role = email.startsWith('admin@') ? 'ADMIN' : 'CUSTOMER';
      db.user = { id: 1, name: role === 'ADMIN' ? 'Executive Admin' : 'Valued Guest', email, role };
      saveState(db);
      return jsonRes({ user: db.user });
    }
    if (path === '/api/auth/register') {
      db.user = { id: Date.now(), name: body.full_name || 'Guest', email: body.email, role: 'CUSTOMER' };
      saveState(db);
      return jsonRes({ user: db.user }, 201);
    }
    if (path === '/api/auth/logout') {
      db.user = null;
      saveState(db);
      return jsonRes({ ok: true });
    }

    // Categories / Collections
    if (path === '/api/categories') return jsonRes({ categories: db.categories || [] });
    if (path === '/api/collections') return jsonRes({ collections: db.collections || [] });

    // Gold rate
    if (path === '/api/gold-rate') {
      const cur = db.gold_rate || { rate_24k_per_gram: 88, seller_margin_percent: 7, tax_percent: 9, source: 'MANUAL_ADMIN', updated_at: '2026-12-24' };
      const r24 = Number(cur.rate_24k_per_gram);
      return jsonRes({
        current: cur,
        is_stale: true,
        rate_notice: 'Static Showcase Reference Rate (GitHub Pages Demo Mode) — Run locally for live SQLite/API backend.',
        karat_rates_per_gram: {
          '24K': +(r24 * 0.999).toFixed(2),
          '22K': +(r24 * 22 / 24).toFixed(2),
          '18K': +(r24 * 18 / 24).toFixed(2),
          '14K': +(r24 * 14 / 24).toFixed(2),
        },
        history: db.gold_history || [cur],
      });
    }

    // Products list
    if (path === '/api/products') {
      let list = (db.products || []).map(p => {
        if (db.site === 'jewelry') return Object.assign({}, p, { pricing: calcGoldPrice(p, db.gold_rate) });
        return p;
      });
      const q = (u.searchParams.get('q') || '').trim().toLowerCase();
      const cat = u.searchParams.get('category') || u.searchParams.get('collection');
      if (cat && cat !== 'all') {
        list = list.filter(p => String(p.category_slug || p.collection_slug || '') === cat);
      }
      if (q) {
        list = list.filter(p => (p.name + ' ' + (p.description || '') + ' ' + (p.material || '')).toLowerCase().includes(q));
      }
      const karat = u.searchParams.get('karat');
      if (karat && karat !== 'all') list = list.filter(p => String(p.karat) === String(karat));
      const gtype = u.searchParams.get('gold_type');
      if (gtype && gtype !== 'all') list = list.filter(p => p.gold_type === gtype);
      const stone = u.searchParams.get('gemstone');
      if (stone && stone !== 'all') list = list.filter(p => (p.gemstone || '').toLowerCase() === stone.toLowerCase());
      if (u.searchParams.get('gift_only') === 'true') list = list.filter(p => p.is_gift == 1);
      return jsonRes({ products: list });
    }

    // Single product by slug
    if (path.startsWith('/api/products/')) {
      const slug = path.replace('/api/products/', '');
      let p = (db.products || []).find(x => x.slug === slug);
      if (!p) return jsonRes({ detail: 'Not found' }, 404);
      if (db.site === 'jewelry') p = Object.assign({}, p, { pricing: calcGoldPrice(p, db.gold_rate) });
      const revs = (db.reviews || []).filter(r => !r.product_id || r.product_id === p.id);
      return jsonRes({ product: p, reviews: revs });
    }

    // Reviews
    if (path === '/api/reviews' && method === 'GET') return jsonRes({ reviews: db.reviews || [] });
    if (path === '/api/reviews' && method === 'POST') {
      const nr = Object.assign({ id: Date.now(), created_at: new Date().toISOString().slice(0, 10) }, body);
      db.reviews = [nr, ...(db.reviews || [])];
      saveState(db);
      return jsonRes({ review: nr }, 201);
    }

    // Wishlist
    if (path === '/api/wishlist') return jsonRes({ items: [] });
    if (path.startsWith('/api/wishlist/')) return jsonRes({ status: 'toggled' });

    // Orders
    if (path === '/api/orders' && method === 'POST') {
      const prefix = db.site === 'coffee' ? 'NC' : (db.site === 'fashion' ? 'A09' : 'AG');
      const num = `${prefix}-2026-${Math.floor(1000 + Math.random() * 9000)}`;
      const ord = {
        id: Date.now(),
        order_number: num,
        customer_name: body.customer_name || 'Guest',
        status: 'CONFIRMED',
        fulfillment_mode: body.fulfillment_type || 'TAKEAWAY',
        shipping_method: body.shipping_method || 'STANDARD',
        total: 120.0,
        gold_rate_snapshot: db.gold_rate ? db.gold_rate.rate_24k_per_gram : 0,
        created_at: new Date().toISOString(),
      };
      db.orders = [ord, ...(db.orders || [])];
      saveState(db);
      return jsonRes({ order_number: num, order: ord, total: ord.total }, 201);
    }
    if (path === '/api/orders/my') return jsonRes({ orders: db.orders || [] });
    if (path.startsWith('/api/orders/track/')) {
      const num = decodeURIComponent(path.replace('/api/orders/track/', ''));
      const o = (db.orders || []).find(x => (x.order_number || '').toUpperCase() === num.toUpperCase());
      return o ? jsonRes({ order: o }) : jsonRes({ detail: 'Order not found' }, 404);
    }

    // Forms (reservations, newsletter, contact, custom requests, appointments)
    if (['/api/reservations', '/api/newsletter', '/api/contact', '/api/custom-requests', '/api/appointments'].includes(path)) {
      return jsonRes({ ok: true, reservation_code: 'RES-2026-8841', reference_code: 'BSP-2026-4410', booking_code: 'APT-2026-7712' }, 201);
    }

    // Admin
    if (path === '/api/admin/dashboard') {
      return jsonRes({
        metrics: {
          total_revenue: 14850,
          total_orders: (db.orders || []).length,
          total_products: (db.products || []).length,
          total_customers: 42,
        },
        orders: db.orders || [],
        products: db.products || [],
        reservations: [],
        custom_requests: [],
        appointments: [],
        gold_history: db.gold_history || [],
      });
    }
    if (path === '/api/admin/gold-rate' && method === 'POST') {
      db.gold_rate = Object.assign({}, db.gold_rate, body, { updated_at: new Date().toISOString() });
      db.gold_history = [db.gold_rate, ...(db.gold_history || [])];
      saveState(db);
      return jsonRes({ rate: db.gold_rate }, 201);
    }

    return jsonRes({ ok: true });
  };
})();

/* NOIRÉ COFFEE — Full-Stack Interactive Client */
const state = {
  products: [],
  modifiers: { sizes: {}, milks: {}, addons: {} },
  category: 'all',
  search: '',
  sort: 'featured',
  fulfillment: 'TAKEAWAY',
  cart: JSON.parse(localStorage.getItem('noire_cart') || '[]'),
  user: null,
};

const EXP_STAGES = [
  { img: './images/coffee_11.webp', caption: 'Stage 01 — Single-estate Ethiopian & Colombian micro-lots selected directly at origin.' },
  { img: './images/coffee_12.webp', caption: 'Stage 02 — Cast-iron small-batch roasting calibrated for clarity and chocolatey sweetness.' },
  { img: './images/coffee_01.webp', caption: 'Stage 03 — 9-bar precision PID extraction with remineralized water.' },
  { img: './images/coffee_02.webp', caption: 'Stage 04 — Silky microfoam art poured into hand-thrown matte ceramic vessels.' },
];

const $ = (id) => document.getElementById(id);

function saveCart() {
  localStorage.setItem('noire_cart', JSON.stringify(state.cart));
  renderCart();
}

function updateClock() {
  const el = $('flagshipClock');
  if (el) el.textContent = new Date().toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
    credentials: 'include',
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || 'Request failed');
  return data;
}

async function loadCategories() {
  const { categories } = await api('/api/categories');
  const tabs = $('categoryTabs');
  tabs.innerHTML = `<button class="cat-tab active" data-cat="all">All Items</button>` +
    categories.map(c => `<button class="cat-tab" data-cat="${c.slug}">${c.name}</button>`).join('');
  tabs.querySelectorAll('.cat-tab').forEach(btn => {
    btn.onclick = () => {
      tabs.querySelectorAll('.cat-tab').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.category = btn.dataset.cat;
      loadProducts();
    };
  });
}

async function loadProducts() {
  const params = new URLSearchParams({ sort: state.sort });
  if (state.category !== 'all') params.set('category', state.category);
  if (state.search.trim()) params.set('q', state.search.trim());
  const data = await api(`/api/products?${params}`);
  state.products = data.products;
  state.modifiers = data.modifiers;
  renderProducts();
}

function renderProducts() {
  const grid = $('productGrid');
  if (!state.products.length) {
    grid.innerHTML = `<p style="grid-column:1/-1;text-align:center;padding:2rem;">No menu items matched your search.</p>`;
    return;
  }
  grid.innerHTML = state.products.map(p => {
    const dots = '●'.repeat(p.roast_level) + '○'.repeat(5 - p.roast_level);
    return `
      <article class="nc-card">
        <div class="nc-card-img-wrap">
          <img src="${p.image_url}" alt="${p.name}" loading="lazy" />
          ${p.badge ? `<span class="nc-card-badge">${p.badge}</span>` : ''}
        </div>
        <div class="nc-card-body">
          <div class="nc-card-top">
            <h3>${p.name}</h3>
            <span class="nc-price">$${Number(p.base_price).toFixed(2)}</span>
          </div>
          <div class="nc-notes">${p.tasting_notes || p.origin}</div>
          <p class="nc-desc">${p.description}</p>
          <div class="nc-card-foot">
            <span class="nc-roast-dots" title="Roast Intensity ${p.roast_level}/5">Roast ${dots}</span>
            <button class="nc-btn-espresso" onclick="openProductModal(${p.id})">${p.is_beverage ? 'Customize & Add' : 'Add to Bag'}</button>
          </div>
        </div>
      </article>
    `;
  }).join('');
}

window.openProductModal = function (productId) {
  const p = state.products.find(x => x.id === productId);
  if (!p) return;
  const body = $('productModalBody');
  const sizeOpts = Object.entries(state.modifiers.sizes).map(([k, v]) => `<option value="${k}">${k}${v ? ` (+$${v.toFixed(2)})` : ''}</option>`).join('');
  const milkOpts = Object.entries(state.modifiers.milks).map(([k, v]) => `<option value="${k}">${k}${v ? ` (+$${v.toFixed(2)})` : ''}</option>`).join('');
  const addonChecks = Object.entries(state.modifiers.addons).map(([k, v]) =>
    `<label style="display:flex;align-items:center;gap:0.45rem;font-size:0.85rem;"><input type="checkbox" name="addon" value="${k}" data-price="${v}" /> ${k} (+$${v.toFixed(2)})</label>`
  ).join('');

  body.innerHTML = `
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:1.5rem;align-items:start;">
      <img src="${p.image_url}" alt="${p.name}" style="border-radius:12px;aspect-ratio:4/3;object-fit:cover;width:100%;" />
      <div>
        <p class="nc-eyebrow">${p.category_name} · ${p.origin}</p>
        <h2 style="font-size:2rem;margin-bottom:0.4rem;">${p.name}</h2>
        <p style="font-size:0.88rem;color:#5A4B42;margin-bottom:1rem;">${p.description}</p>
        <p class="nc-notes" style="margin-bottom:1rem;">Notes: ${p.tasting_notes}</p>
        ${p.is_beverage ? `
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:0.65rem;margin-bottom:0.9rem;">
            <label style="font-size:0.8rem;">Size<select id="modSize" style="width:100%;min-height:40px;">${sizeOpts}</select></label>
            <label style="font-size:0.8rem;">Milk<select id="modMilk" style="width:100%;min-height:40px;">${milkOpts}</select></label>
          </div>
          <div style="margin-bottom:1rem;"><strong style="font-size:0.8rem;display:block;margin-bottom:0.4rem;">Add-Ons</strong><div style="display:grid;grid-template-columns:1fr 1fr;gap:0.35rem;">${addonChecks}</div></div>
        ` : ''}
        <div style="display:flex;align-items:center;gap:0.8rem;margin-bottom:1rem;">
          <label style="font-size:0.8rem;">Qty <input type="number" id="modQty" value="1" min="1" max="${p.stock}" style="width:70px;min-height:40px;padding:0.3rem;" /></label>
          <strong style="font-size:1.3rem;" id="modLivePrice">$${Number(p.base_price).toFixed(2)}</strong>
        </div>
        <button class="nc-btn-copper nc-btn-full" id="btnConfirmAdd">Add to Bag</button>
      </div>
    </div>
  `;

  const calcPrice = () => {
    let unit = Number(p.base_price);
    if (p.is_beverage) {
      unit += Number(state.modifiers.sizes[$('modSize').value] || 0);
      unit += Number(state.modifiers.milks[$('modMilk').value] || 0);
      body.querySelectorAll('input[name="addon"]:checked').forEach(cb => unit += Number(cb.dataset.price));
    }
    const qty = Math.max(1, parseInt($('modQty').value || '1', 10));
    $('modLivePrice').textContent = `$${(unit * qty).toFixed(2)}`;
    return { unit, qty };
  };

  body.querySelectorAll('select, input').forEach(el => el.addEventListener('change', calcPrice));
  $('btnConfirmAdd').onclick = () => {
    const { unit, qty } = calcPrice();
    const addons = p.is_beverage ? [...body.querySelectorAll('input[name="addon"]:checked')].map(c => c.value) : [];
    state.cart.push({
      product_id: p.id,
      name: p.name,
      size: p.is_beverage ? $('modSize').value : 'Regular',
      milk: p.is_beverage ? $('modMilk').value : 'None',
      addons,
      quantity: qty,
      unit_price: Number(unit.toFixed(2)),
    });
    saveCart();
    $('productModal').classList.add('hidden');
    $('cartDrawer').classList.remove('hidden');
  };

  $('productModal').classList.remove('hidden');
};

function renderCart() {
  const count = state.cart.reduce((s, i) => s + i.quantity, 0);
  $('cartCount').textContent = count;
  const wrap = $('cartItems');
  if (!state.cart.length) {
    wrap.innerHTML = `<p style="color:#6B5B51;">Your order bag is empty. Select a signature espresso or pastry to begin.</p>`;
    $('cartTotals').innerHTML = `<strong>Total: $0.00</strong>`;
    return;
  }
  wrap.innerHTML = state.cart.map((item, idx) => `
    <div class="nc-cart-item">
      <div>
        <strong>${item.name} × ${item.quantity}</strong>
        <div style="font-size:0.78rem;color:#6B5B51;">${item.size} · ${item.milk}${item.addons.length ? ' · ' + item.addons.join(', ') : ''}</div>
      </div>
      <div style="text-align:right;">
        <strong>$${(item.unit_price * item.quantity).toFixed(2)}</strong>
        <div style="display:flex;gap:0.35rem;margin-top:0.25rem;">
          <button onclick="updateCartQty(${idx}, -1)" style="padding:0 0.45rem;cursor:pointer;">−</button>
          <button onclick="updateCartQty(${idx}, 1)" style="padding:0 0.45rem;cursor:pointer;">+</button>
        </div>
      </div>
    </div>
  `).join('');
  const subtotal = state.cart.reduce((s, i) => s + i.unit_price * i.quantity, 0);
  const fee = state.fulfillment === 'DELIVERY' && subtotal < 35 ? 4.50 : 0;
  $('cartTotals').innerHTML = `
    <div style="display:flex;justify-content:space-between;font-size:0.88rem;"><span>Mode:</span><strong>${state.fulfillment.replace('_', ' ')}</strong></div>
    <div style="display:flex;justify-content:space-between;font-size:0.88rem;"><span>Subtotal:</span><span>$${subtotal.toFixed(2)}</span></div>
    <div style="display:flex;justify-content:space-between;font-size:0.88rem;"><span>Delivery Fee:</span><span>$${fee.toFixed(2)}</span></div>
    <div style="display:flex;justify-content:space-between;font-size:1.05rem;margin-top:0.25rem;"><strong>Estimated Total:</strong><strong>$${(subtotal + fee).toFixed(2)}</strong></div>
  `;
}

window.updateCartQty = function (idx, delta) {
  state.cart[idx].quantity += delta;
  if (state.cart[idx].quantity <= 0) state.cart.splice(idx, 1);
  saveCart();
};

async function loadReviews() {
  const { reviews } = await api('/api/reviews');
  $('reviewsGrid').innerHTML = reviews.map(r => `
    <article class="nc-review-card">
      <div class="nc-stars">${'★'.repeat(r.rating)}${'☆'.repeat(5 - r.rating)}</div>
      <p style="margin-bottom:0.75rem;">"${r.comment}"</p>
      <div style="font-size:0.78rem;color:#6B5B51;"><strong>${r.author_name}</strong> · ${r.created_at.slice(0, 10)}</div>
    </article>
  `).join('');
}

async function checkAuth() {
  try {
    const { user } = await api('/api/auth/session');
    if (!user) throw new Error('unauthenticated');
    state.user = user;
    $('btnAuthOpen').textContent = `${user.name.split(' ')[0]} (Sign Out)`;
    if (user.role === 'ADMIN' || user.role === 'STAFF') $('btnAdminOpen').classList.remove('hidden');
  } catch {
    state.user = null;
    $('btnAuthOpen').textContent = 'Sign In';
    $('btnAdminOpen').classList.add('hidden');
  }
}

async function loadAdminDashboard() {
  const body = $('adminBody');
  try {
    const data = await api('/api/admin/dashboard');
    const maxRev = Math.max(1, ...data.best_sellers.map(b => b.revenue));
    const chartBars = data.best_sellers.map(b => `
      <div style="display:grid;grid-template-columns:150px 1fr 70px;gap:0.75rem;align-items:center;margin-bottom:0.45rem;font-size:0.82rem;">
        <span>${b.product_name}</span>
        <div style="background:#E6DDD0;height:14px;border-radius:99px;overflow:hidden;"><div style="width:${(b.revenue / maxRev) * 100}%;height:100%;background:#B8734B;"></div></div>
        <strong>$${Number(b.revenue).toFixed(2)}</strong>
      </div>
    `).join('');

    body.innerHTML = `
      <div class="nc-admin-kpis">
        <div class="nc-kpi-box"><span>Total Revenue</span><strong>$${data.kpis.total_revenue.toFixed(2)}</strong></div>
        <div class="nc-kpi-box"><span>Total Orders</span><strong>${data.kpis.total_orders}</strong></div>
        <div class="nc-kpi-box"><span>Customers</span><strong>${data.kpis.total_customers}</strong></div>
        <div class="nc-kpi-box"><span>Reservations</span><strong>${data.kpis.total_reservations}</strong></div>
      </div>
      <div style="margin:1.25rem 0;"><h4>Top Selling Products</h4>${chartBars || '<p>No sales yet.</p>'}</div>
      <h4>Recent Orders (Live Status Management)</h4>
      <table class="nc-admin-table">
        <thead><tr><th>Order #</th><th>Customer</th><th>Mode</th><th>Total</th><th>Status</th><th>Update</th></tr></thead>
        <tbody>
          ${data.recent_orders.map(o => `
            <tr>
              <td><strong>${o.order_number}</strong></td>
              <td>${o.customer_name}</td>
              <td>${o.fulfillment_type}</td>
              <td>$${Number(o.total_amount).toFixed(2)}</td>
              <td>${o.status}</td>
              <td>
                <select onchange="updateOrderStatus(${o.id}, this.value)">
                  ${['CONFIRMED','PREPARING','READY','COMPLETED','CANCELLED'].map(s => `<option value="${s}" ${o.status===s?'selected':''}>${s}</option>`).join('')}
                </select>
              </td>
            </tr>
          `).join('')}
        </tbody>
      </table>
      <h4 style="margin-top:1.5rem;">Upcoming Table Reservations</h4>
      <table class="nc-admin-table">
        <thead><tr><th>Code</th><th>Guest</th><th>Date & Time</th><th>Party</th><th>Area</th></tr></thead>
        <tbody>
          ${data.reservations.map(r => `<tr><td>${r.confirmation_code}</td><td>${r.guest_name}</td><td>${r.reservation_date} ${r.reservation_time}</td><td>${r.party_size}</td><td>${r.seating_area}</td></tr>`).join('')}
        </tbody>
      </table>
    `;
  } catch (err) {
    body.innerHTML = `<p style="color:crimson;">${err.message}</p>`;
  }
}

window.updateOrderStatus = async function (orderId, status) {
  await api(`/api/admin/orders/${orderId}`, { method: 'PATCH', body: JSON.stringify({ status }) });
  loadAdminDashboard();
};

function bindEvents() {
  $('btnMobileMenu').onclick = () => $('ncNav').classList.toggle('open');
  $('btnCartOpen').onclick = () => $('cartDrawer').classList.remove('hidden');
  $('btnHeroOrder').onclick = () => { $('menu').scrollIntoView({ behavior: 'smooth' }); };
  $('btnTrackOpen').onclick = () => $('trackModal').classList.remove('hidden');
  $('btnReviewOpen').onclick = () => $('reviewModal').classList.remove('hidden');
  $('btnAdminOpen').onclick = () => { $('adminModal').classList.remove('hidden'); loadAdminDashboard(); };
  $('btnRefreshAdmin').onclick = loadAdminDashboard;

  $('btnAuthOpen').onclick = async () => {
    if (state.user) {
      await api('/api/auth/logout', { method: 'POST' });
      checkAuth();
    } else {
      $('authModal').classList.remove('hidden');
    }
  };

  document.querySelectorAll('[data-close]').forEach(btn => {
    btn.onclick = () => $(btn.dataset.close).classList.add('hidden');
  });

  // 5 Hero Concept Switcher
  document.querySelectorAll('.hero-chip').forEach(btn => {
    btn.onclick = () => {
      document.querySelectorAll('.hero-chip').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      const hero = $('heroSection');
      hero.className = `nc-hero nc-hero-${btn.dataset.hero}`;
    };
  });

  // Fulfillment Mode Switcher
  document.querySelectorAll('.fulfill-btn').forEach(btn => {
    btn.onclick = () => {
      document.querySelectorAll('.fulfill-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      state.fulfillment = btn.dataset.mode;
      $('deliveryAddrInput').classList.toggle('hidden', state.fulfillment !== 'DELIVERY');
      $('tableNumInput').classList.toggle('hidden', state.fulfillment !== 'DINE_IN');
      renderCart();
    };
  });

  // Search & Sort
  $('menuSearch').oninput = (e) => { state.search = e.target.value; loadProducts(); };
  $('menuSort').onchange = (e) => { state.sort = e.target.value; loadProducts(); };

  // Experience Stepper
  document.querySelectorAll('.exp-step').forEach(btn => {
    btn.onclick = () => {
      document.querySelectorAll('.exp-step').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      const s = EXP_STAGES[Number(btn.dataset.step)];
      $('expImage').src = s.img;
      $('expCaption').textContent = s.caption;
    };
  });

  // Checkout Submit
  $('checkoutForm').onsubmit = async (e) => {
    e.preventDefault();
    if (!state.cart.length) return;
    const fd = new FormData(e.target);
    try {
      const res = await api('/api/orders', {
        method: 'POST',
        body: JSON.stringify({
          customer_name: fd.get('customer_name'),
          customer_email: fd.get('customer_email'),
          fulfillment_type: state.fulfillment,
          delivery_address: fd.get('delivery_address') || '',
          table_number: fd.get('table_number') || '',
          coupon_code: $('couponInput').value || '',
          items: state.cart.map(i => ({ product_id: i.product_id, quantity: i.quantity, size: i.size, milk: i.milk, addons: i.addons })),
        }),
      });
      $('checkoutMsg').textContent = `Order confirmed! #${res.order.order_number} · Total $${res.order.total_amount.toFixed(2)}`;
      state.cart = [];
      saveCart();
      e.target.reset();
    } catch (err) {
      $('checkoutMsg').textContent = err.message;
    }
  };

  // Reservation Form
  $('reservationForm').onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      const res = await api('/api/reservations', {
        method: 'POST',
        body: JSON.stringify({
          guest_name: fd.get('guest_name'),
          guest_email: fd.get('guest_email'),
          reservation_date: fd.get('reservation_date'),
          reservation_time: fd.get('reservation_time'),
          party_size: Number(fd.get('party_size')),
          seating_area: fd.get('seating_area'),
          special_requests: fd.get('special_requests') || '',
        }),
      });
      $('reservationMsg').textContent = `Confirmed! Code ${res.reservation.confirmation_code} for ${res.reservation.party_size} guests on ${res.reservation.reservation_date}.`;
      e.target.reset();
    } catch (err) {
      $('reservationMsg').textContent = err.message;
    }
  };

  // Auth Tabs & Submit
  document.querySelectorAll('.auth-tab').forEach(tab => {
    tab.onclick = () => {
      document.querySelectorAll('.auth-tab').forEach(t => t.classList.remove('active'));
      tab.classList.add('active');
      $('loginForm').classList.toggle('hidden', tab.dataset.auth !== 'login');
      $('registerForm').classList.toggle('hidden', tab.dataset.auth !== 'register');
    };
  });
  $('loginForm').onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/auth/login', { method: 'POST', body: JSON.stringify({ email: fd.get('email'), password: fd.get('password') }) });
      $('authModal').classList.add('hidden');
      checkAuth();
    } catch (err) { $('authMsg').textContent = err.message; }
  };
  $('registerForm').onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/auth/register', { method: 'POST', body: JSON.stringify({ full_name: fd.get('full_name'), email: fd.get('email'), password: fd.get('password') }) });
      $('authModal').classList.add('hidden');
      checkAuth();
    } catch (err) { $('authMsg').textContent = err.message; }
  };

  // Track, Review, Contact, Newsletter, Legal
  $('trackForm').onsubmit = async (e) => {
    e.preventDefault();
    try {
      const data = await api(`/api/orders/track/${encodeURIComponent($('trackInput').value.trim())}`);
      $('trackResult').innerHTML = `<p style="margin-top:1rem;"><strong>${data.order.order_number}</strong> — Status: <strong>${data.order.status}</strong> (${data.order.fulfillment_type})<br/>Total: $${Number(data.order.total_amount).toFixed(2)} · Tracking: ${data.order.tracking_code}</p>`;
    } catch (err) { $('trackResult').textContent = err.message; }
  };
  $('reviewForm').onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/reviews', { method: 'POST', body: JSON.stringify({ author_name: fd.get('author_name'), rating: Number(fd.get('rating')), comment: fd.get('comment') }) });
      $('reviewModal').classList.add('hidden');
      e.target.reset();
      loadReviews();
    } catch (err) { $('reviewMsg').textContent = err.message; }
  };
  $('contactForm').onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/contact', { method: 'POST', body: JSON.stringify({ name: fd.get('name'), email: fd.get('email'), subject: fd.get('subject'), message: fd.get('message') }) });
      $('contactMsg').textContent = 'Thank you — our SoHo concierge has received your inquiry.';
      e.target.reset();
    } catch (err) { $('contactMsg').textContent = err.message; }
  };
  $('newsletterForm').onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api('/api/newsletter', { method: 'POST', body: JSON.stringify({ email: fd.get('email') }) });
      $('newsletterMsg').textContent = 'Welcome to the NOIRÉ Journal. Use code NOIRE10 at checkout.';
      e.target.reset();
    } catch (err) { $('newsletterMsg').textContent = err.message; }
  };
  document.querySelectorAll('[data-legal]').forEach(btn => {
    btn.onclick = () => {
      $('legalBody').innerHTML = btn.dataset.legal === 'privacy'
        ? '<h3>Privacy Policy</h3><p style="margin-top:0.75rem;font-size:0.88rem;">NOIRÉ COFFEE collects only order, reservation, and account details necessary to fulfill hospitality services. Passwords are stored using salted PBKDF2-SHA256 hashing and never shared with third parties.</p>'
        : '<h3>Terms & Conditions</h3><p style="margin-top:0.75rem;font-size:0.88rem;">Online orders are prepared fresh to order. Table reservations are held for 15 minutes past booking time. Test checkout mode is active until a live merchant gateway is configured.</p>';
      $('legalModal').classList.remove('hidden');
    };
  });
}

(async function init() {
  bindEvents();
  updateClock();
  setInterval(updateClock, 1000);
  renderCart();
  await Promise.all([loadCategories(), loadProducts(), loadReviews(), checkAuth()]);
})();

// Session 2: Customer Order History & Mobile Sticky Bar Sync
async function loadMyOrders() {
  const box = $('ordersHistoryList');
  if (!box) return;
  box.innerHTML = '<p style="font-size:0.85rem;">Fetching your orders...</p>';
  try {
    const res = await api('/api/orders/my');
    const orders = res.orders || [];
    if (!orders.length) {
      box.innerHTML = '<p style="font-size:0.86rem;color:var(--muted);">No orders placed yet. Explore the menu to start your first order.</p>';
      return;
    }
    box.innerHTML = orders.map(o => `
      <div class="nc-order-card">
        <div class="nc-order-card-head">
          <span>${o.order_number}</span>
          <span>$${Number(o.total).toFixed(2)}</span>
        </div>
        <div style="font-size:0.8rem;color:#555;">
          Status: <strong>${o.status}</strong> · Mode: ${o.fulfillment_mode} · ${String(o.created_at || '').slice(0, 16)}
        </div>
      </div>
    `).join('');
  } catch (err) {
    box.innerHTML = `<p style="color:#b00020;font-size:0.85rem;">${err.message}</p>`;
  }
}

(function wireSession2Coffee() {
  const origRenderCart = typeof renderCart === 'function' ? renderCart : null;
  if (origRenderCart) {
    window.syncMobileBar = () => {
      const cnt = state.cart.reduce((s, i) => s + i.quantity, 0);
      const sub = state.cart.reduce((s, i) => s + i.unit_price * i.quantity, 0);
      if ($('mobCartCount')) $('mobCartCount').textContent = `${cnt} item${cnt === 1 ? '' : 's'}`;
      if ($('mobCartTotal')) $('mobCartTotal').textContent = `$${sub.toFixed(2)}`;
    };
    const _rc = renderCart;
    renderCart = function () { _rc(); window.syncMobileBar(); };
    window.syncMobileBar();
  }
  const origCheckAuth = typeof checkAuth === 'function' ? checkAuth : null;
  if (origCheckAuth) {
    const _ca = checkAuth;
    checkAuth = async function () {
      await _ca();
      if ($('btnMyOrders')) $('btnMyOrders').classList.toggle('hidden', !state.user);
    };
  }
  if ($('btnMyOrders')) {
    $('btnMyOrders').onclick = () => {
      $('ordersModal').classList.remove('hidden');
      loadMyOrders();
    };
  }
  if ($('btnMobCartOpen')) {
    $('btnMobCartOpen').onclick = () => $('cartDrawer').classList.remove('hidden');
  }
})();
