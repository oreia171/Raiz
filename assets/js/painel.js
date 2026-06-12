const bootstrapElement = document.getElementById("site-data");
const bootstrapPayload = bootstrapElement ? JSON.parse(bootstrapElement.textContent || "{}") : {};

const SECTION_DEFINITIONS = [
  { id: "intro", label: "Intro" },
  { id: "madeiras", label: "Madeiras" },
  { id: "destaques", label: "Destaques" },
  { id: "sob-medida", label: "Sob medida" },
  { id: "catalogo", label: "Catalogo" },
  { id: "processo", label: "Processo" },
  { id: "faq", label: "FAQ" },
  { id: "contato", label: "Contato" }
];

let defaults = clone(bootstrapPayload.defaults || { settings: {}, catalog: [], finance: [] });
let catalog = [];
let settings = {};
let sales = [];
let selectedId = "";
let selectedSaleId = "";

const loginView = document.querySelector("[data-login-view]");
const dashboard = document.querySelector("[data-dashboard]");
const loginForm = document.querySelector("[data-login-form]");
const loginError = document.querySelector("[data-login-error]");
const itemList = document.querySelector("[data-item-list]");
const editorForm = document.querySelector("[data-editor-form]");
const editorTitle = document.querySelector("[data-editor-title]");
const preview = document.querySelector("[data-preview]");
const panelUser = document.querySelector("[data-panel-user]");
const searchInput = document.querySelector("[data-search]");
const totalItems = document.querySelector("[data-total-items]");
const visibleItems = document.querySelector("[data-visible-items]");
const hiddenItems = document.querySelector("[data-hidden-items]");
const saveStatus = document.querySelector("[data-save-status]");
const tabButtons = document.querySelectorAll("[data-tab-button]");
const tabPanels = document.querySelectorAll("[data-tab-panel]");
const sectionButtons = document.querySelectorAll("[data-section-button]");
const sectionPanels = document.querySelectorAll("[data-section-panel]");
const settingsForm = document.querySelector("[data-settings-form]");
const settingsStatus = document.querySelector("[data-settings-status]");
const sectionOrderList = document.querySelector("[data-section-order-list]");
const layoutPreview = document.querySelector("[data-layout-preview]");
const saleForm = document.querySelector("[data-sale-form]");
const saleList = document.querySelector("[data-sale-list]");
const saleSearch = document.querySelector("[data-sale-search]");
const financeStatus = document.querySelector("[data-finance-status]");
const receiptPreview = document.querySelector("[data-receipt-preview]");
const financeTotal = document.querySelector("[data-finance-total]");
const financePaid = document.querySelector("[data-finance-paid]");
const financePending = document.querySelector("[data-finance-pending]");
const financeTabButtons = document.querySelectorAll("[data-finance-tab-button]");
const financeTabPanels = document.querySelectorAll("[data-finance-tab-panel]");

function escapeText(value = "") {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#039;"
  }[char]));
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

async function api(path, options = {}) {
  const request = {
    method: options.method || "GET",
    credentials: "same-origin",
    headers: {
      Accept: "application/json",
      ...(options.body !== undefined ? { "Content-Type": "application/json" } : {})
    }
  };

  if (options.body !== undefined) {
    request.body = JSON.stringify(options.body);
  }

  const response = await fetch(path, request);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.error || "Nao foi possivel concluir a acao.");
  }
  return payload;
}

function makeId(title) {
  const base = String(title || "item")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/(^-|-$)/g, "");
  return `${base || "item"}-${Date.now().toString(36)}`;
}

function currency(value) {
  return Number(value || 0).toLocaleString("pt-BR", {
    style: "currency",
    currency: "BRL"
  });
}

function saleNetValue(sale) {
  return Math.max(0, Number(sale.amount || 0) - Number(sale.discount || 0));
}

function setLoginState(authenticated) {
  loginView.hidden = authenticated;
  dashboard.hidden = !authenticated;
}

function flashText(element, message) {
  element.textContent = message;
  clearTimeout(element._timeoutId);
  element._timeoutId = setTimeout(() => {
    element.textContent = "";
  }, 2400);
}

function readImageFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function ensureSectionOrder(order) {
  const current = Array.isArray(order) ? [...order] : [];
  SECTION_DEFINITIONS.forEach((section) => {
    if (!current.includes(section.id)) current.push(section.id);
  });
  return current.filter((value) => SECTION_DEFINITIONS.some((entry) => entry.id === value));
}

function sortVisibleCatalog(items) {
  return items.filter((item) => item.visible !== false);
}

function moveArrayItem(list, fromIndex, delta) {
  const nextIndex = fromIndex + delta;
  if (fromIndex < 0 || nextIndex < 0 || nextIndex >= list.length) return list;
  const copy = [...list];
  const [item] = copy.splice(fromIndex, 1);
  copy.splice(nextIndex, 0, item);
  return copy;
}

function updateSummary() {
  totalItems.textContent = catalog.length;
  visibleItems.textContent = catalog.filter((item) => item.visible !== false).length;
  hiddenItems.textContent = catalog.filter((item) => item.visible === false).length;
}

function buildCatalogPreviewCard(item) {
  const details = (item.details || []).filter((detail) => detail.label || detail.value).map((detail) => `
      <div><dt>${escapeText(detail.label)}</dt><dd>${escapeText(detail.value)}</dd></div>
    `).join("");
  const imageHtml = item.image
    ? `<img class="catalog-photo-image" src="${escapeText(item.image)}" alt="${escapeText(item.title)}" width="960" height="600">`
    : "";
  const photoState = item.image ? " has-image" : "";
  const featured = item.featured ? '<span class="catalog-featured">Destaque</span>' : "";
  const group = item.group ? `<span class="catalog-group">${escapeText(item.group)}</span>` : "";
  return `
    <article class="catalog-card">
      <div class="catalog-photo ${escapeText(item.photoClass || "photo-center-table")}${photoState}">
        ${imageHtml}
      </div>
      <div class="catalog-info">
        <span class="catalog-tag">${escapeText(item.tag)}</span>
        ${group}
        ${featured}
        <h3>${escapeText(item.title)}</h3>
        <p>${escapeText(item.description)}</p>
        ${item.stock ? `<span class="catalog-stock">${escapeText(item.stock)}</span>` : ""}
        <dl>${details}</dl>
      </div>
    </article>
  `;
}

function renderPreview(item) {
  preview.innerHTML = buildCatalogPreviewCard(item);
}

function renderList() {
  const term = searchInput.value.trim().toLowerCase();
  const items = catalog.filter((item) => {
    if (!term) return true;
    return [item.title, item.tag, item.group, item.stock, item.description]
      .join(" ")
      .toLowerCase()
      .includes(term);
  });

  if (!items.length) {
    itemList.innerHTML = '<p class="panel-empty">Nenhum item encontrado.</p>';
    return;
  }

  itemList.innerHTML = items.map((item) => `
    <button class="panel-item ${item.id === selectedId ? "is-active" : ""}" type="button" data-id="${escapeText(item.id)}">
      <span>
        <strong>${escapeText(item.title)}</strong>
        <small>${escapeText(item.group || "Catalogo")} - ${escapeText(item.stock || "Sem estoque informado")}</small>
      </span>
      <em>${item.visible === false ? "Oculto" : "Visivel"}</em>
    </button>
  `).join("");
}

function fillEditor(id) {
  const item = catalog.find((entry) => entry.id === id) || catalog[0];
  if (!item) {
    editorForm.reset();
    editorForm.elements.id.value = "";
    preview.innerHTML = '<p class="panel-empty">Crie um item para ver a previa.</p>';
    renderList();
    return;
  }

  selectedId = item.id;
  editorTitle.textContent = item.title;
  editorForm.elements.id.value = item.id;
  editorForm.elements.title.value = item.title || "";
  editorForm.elements.tag.value = item.tag || "";
  editorForm.elements.group.value = item.group || "";
  editorForm.elements.stock.value = item.stock || "";
  editorForm.elements.photoClass.value = item.photoClass || "photo-center-table";
  editorForm.elements.image.value = item.image || "";
  editorForm.elements.imageFile.value = "";
  editorForm.elements.description.value = item.description || "";
  editorForm.elements.visible.checked = item.visible !== false;
  editorForm.elements.featured.checked = item.featured === true;
  editorForm.elements.detailLabel1.value = item.details?.[0]?.label || "";
  editorForm.elements.detailValue1.value = item.details?.[0]?.value || "";
  editorForm.elements.detailLabel2.value = item.details?.[1]?.label || "";
  editorForm.elements.detailValue2.value = item.details?.[1]?.value || "";
  renderPreview(item);
  renderList();
}

function readFormItem() {
  const form = editorForm.elements;
  return {
    id: form.id.value || makeId(form.title.value),
    title: form.title.value.trim(),
    tag: form.tag.value.trim(),
    group: form.group.value.trim() || "Catalogo",
    stock: form.stock.value.trim(),
    photoClass: form.photoClass.value,
    image: form.image.value.trim(),
    description: form.description.value.trim(),
    visible: form.visible.checked,
    featured: form.featured.checked,
    details: [
      { label: form.detailLabel1.value.trim(), value: form.detailValue1.value.trim() },
      { label: form.detailLabel2.value.trim(), value: form.detailValue2.value.trim() }
    ].filter((detail) => detail.label || detail.value)
  };
}

function normalizeSettings(raw) {
  const next = { ...(defaults.settings || {}), ...(raw || {}) };
  next.homeSectionsOrder = ensureSectionOrder(next.homeSectionsOrder || defaults.settings?.homeSectionsOrder);
  next.catalogHomeMode = next.catalogHomeMode || "teaser";
  next.catalogPageMode = next.catalogPageMode || "grouped";
  next.catalogHomeCount = String(next.catalogHomeCount || 6);
  next.catalogPerPage = String(next.catalogPerPage || 8);
  next.catalogColumnsDesktop = String(next.catalogColumnsDesktop || 2);
  next.catalogCardScale = String(next.catalogCardScale || 100);
  return next;
}

function fillSettings() {
  settings = normalizeSettings(settings);
  Object.entries(settings).forEach(([key, value]) => {
    if (settingsForm.elements[key]) settingsForm.elements[key].value = value ?? "";
  });
  renderSectionOrderEditor();
  renderLayoutPreview();
}

function collectSettingsFromForm() {
  const formData = new FormData(settingsForm);
  const next = Object.fromEntries(formData.entries());
  next.homeSectionsOrder = ensureSectionOrder(settings.homeSectionsOrder);
  return normalizeSettings(next);
}

function renderSectionOrderEditor() {
  const order = ensureSectionOrder(settings.homeSectionsOrder);
  sectionOrderList.innerHTML = order.map((id, index) => {
    const section = SECTION_DEFINITIONS.find((entry) => entry.id === id);
    return `
      <div class="layout-order-item">
        <strong>${escapeText(section?.label || id)}</strong>
        <div class="layout-order-actions">
          <button class="button secondary" type="button" data-section-move="${escapeText(id)}" data-direction="-1" ${index === 0 ? "disabled" : ""}>Subir</button>
          <button class="button secondary" type="button" data-section-move="${escapeText(id)}" data-direction="1" ${index === order.length - 1 ? "disabled" : ""}>Descer</button>
        </div>
      </div>
    `;
  }).join("");
}

function visibleCatalogForPreview() {
  return sortVisibleCatalog(catalog);
}

function previewCatalogSlice() {
  const items = visibleCatalogForPreview();
  const count = Number(settings.catalogHomeCount || 6);
  if (settings.catalogHomeMode === "pagination") {
    return items.slice(0, Number(settings.catalogPerPage || 8));
  }
  if (settings.catalogHomeMode === "teaser") {
    return items.slice(0, count);
  }
  return items;
}

function renderLayoutPreview() {
  if (!layoutPreview) return;
  const order = ensureSectionOrder(settings.homeSectionsOrder);
  const cards = previewCatalogSlice().slice(0, 6).map((item) => `
    <article class="layout-preview-card">
      <strong>${escapeText(item.title)}</strong>
      <span>${escapeText(item.group || "Catalogo")}</span>
    </article>
  `).join("");

  const sectionMap = {
    intro: '<div class="layout-preview-section"><strong>Intro</strong><span>Texto de abertura e posicionamento da marca.</span></div>',
    madeiras: '<div class="layout-preview-section"><strong>Madeiras</strong><span>Bloco com tipos principais de madeira.</span></div>',
    destaques: '<div class="layout-preview-section"><strong>Destaques</strong><span>Posts visuais e prova social.</span></div>',
    "sob-medida": '<div class="layout-preview-section"><strong>Sob medida</strong><span>Projetos personalizados e diferenciais.</span></div>',
    catalogo: `
      <div class="layout-preview-section is-catalog" style="--preview-columns:${escapeText(settings.catalogColumnsDesktop || 2)};">
        <strong>Catalogo na home</strong>
        <span>Modo: ${escapeText(settings.catalogHomeMode)} | Cards: ${escapeText(settings.catalogHomeCount)} | Escala: ${escapeText(settings.catalogCardScale)}%</span>
        <div class="layout-preview-grid">${cards || '<span>Sem itens visiveis.</span>'}</div>
      </div>
    `,
    processo: '<div class="layout-preview-section"><strong>Processo</strong><span>Passo a passo de compra.</span></div>',
    faq: '<div class="layout-preview-section"><strong>FAQ</strong><span>Perguntas frequentes para SEO e conversao.</span></div>',
    contato: '<div class="layout-preview-section"><strong>Contato</strong><span>Endereco, horario e botoes de acao.</span></div>'
  };

  layoutPreview.innerHTML = order.map((id) => sectionMap[id]).join("");
}

function updateFinanceSummary() {
  const validSales = sales.filter((sale) => sale.paymentStatus !== "Cancelado");
  const total = validSales.reduce((sum, sale) => sum + saleNetValue(sale), 0);
  const paid = validSales.filter((sale) => sale.paymentStatus === "Pago").reduce((sum, sale) => sum + saleNetValue(sale), 0);
  financeTotal.textContent = currency(total);
  financePaid.textContent = currency(paid);
  financePending.textContent = currency(total - paid);
}

function renderReceipt(sale) {
  receiptPreview.innerHTML = `
    <div class="receipt-box">
      <strong>Recibo simples</strong>
      <p>Recebemos de <b>${escapeText(sale.customer || "cliente")}</b> o valor de <b>${currency(saleNetValue(sale))}</b> referente a <b>${escapeText(sale.product || "produto/servico")}</b>.</p>
      <p>Forma de pagamento: ${escapeText(sale.paymentMethod || "-")} - Status: ${escapeText(sale.paymentStatus || "-")}</p>
      <p>Data: ${escapeText(sale.date || new Date().toLocaleDateString("pt-BR"))}</p>
      <small>Madeireira e Marcenaria Raiz</small>
    </div>
  `;
}

function renderSales() {
  updateFinanceSummary();
  const term = saleSearch.value.trim().toLowerCase();
  const filtered = sales.filter((sale) => {
    if (!term) return true;
    return [sale.customer, sale.product, sale.paymentStatus, sale.invoiceStatus, sale.invoiceNumber]
      .join(" ")
      .toLowerCase()
      .includes(term);
  });

  if (!filtered.length) {
    saleList.innerHTML = '<p class="panel-empty">Nenhuma venda cadastrada.</p>';
    return;
  }

  saleList.innerHTML = filtered.map((sale) => `
    <button class="finance-sale ${sale.id === selectedSaleId ? "is-active" : ""}" type="button" data-sale-id="${escapeText(sale.id)}">
      <span>
        <strong>${escapeText(sale.customer || "Cliente sem nome")}</strong>
        <small>${escapeText(sale.product || "Produto")} - ${currency(saleNetValue(sale))}</small>
      </span>
      <em>${escapeText(sale.paymentStatus || "Pendente")}</em>
    </button>
  `).join("");
}

function fillSaleEditor(id) {
  const sale = sales.find((entry) => entry.id === id) || sales[0];
  if (!sale) {
    saleForm.reset();
    saleForm.elements.id.value = "";
    renderReceipt({});
    renderSales();
    return;
  }

  selectedSaleId = sale.id;
  Array.from(saleForm.elements).forEach((field) => {
    if (!field.name) return;
    field.value = sale[field.name] ?? "";
  });
  renderReceipt(sale);
  renderSales();
}

function readSaleForm() {
  const form = saleForm.elements;
  return {
    id: form.id.value || makeId("venda"),
    product: form.product.value.trim(),
    amount: Number(form.amount.value || 0),
    discount: Number(form.discount.value || 0),
    paymentMethod: form.paymentMethod.value,
    paymentStatus: form.paymentStatus.value,
    date: form.date.value,
    customer: form.customer.value.trim(),
    document: form.document.value.trim(),
    phone: form.phone.value.trim(),
    customerAddress: form.customerAddress.value.trim(),
    invoiceStatus: form.invoiceStatus.value,
    invoiceNumber: form.invoiceNumber.value.trim(),
    notes: form.notes.value.trim()
  };
}

async function persistCatalog(message) {
  const response = await api("/api/panel/catalog", {
    method: "PUT",
    body: { catalog }
  });
  catalog = response.catalog || [];
  updateSummary();
  renderList();
  fillEditor(selectedId);
  renderLayoutPreview();
  flashText(saveStatus, message);
}

async function persistSettings(message) {
  const response = await api("/api/panel/settings", {
    method: "PUT",
    body: { settings }
  });
  settings = normalizeSettings(response.settings || {});
  fillSettings();
  flashText(settingsStatus, message);
}

async function persistFinance(message) {
  const response = await api("/api/panel/finance", {
    method: "PUT",
    body: { finance: sales }
  });
  sales = response.finance || [];
  renderSales();
  fillSaleEditor(selectedSaleId);
  flashText(financeStatus, message);
}

async function bootstrapDashboard() {
  const payload = await api("/api/panel/bootstrap");
  defaults = clone(payload.defaults || defaults);
  catalog = payload.catalog || [];
  settings = normalizeSettings(payload.settings || {});
  sales = payload.finance || [];
  selectedId = catalog[0]?.id || "";
  selectedSaleId = sales[0]?.id || "";
  panelUser.textContent = payload.user ? `${payload.user.role} - codigo ${payload.user.code}` : "";
  setLoginState(true);
  fillSettings();
  updateSummary();
  renderList();
  fillEditor(selectedId);
  renderSales();
  fillSaleEditor(selectedSaleId);
}

function showLogin() {
  setLoginState(false);
  loginForm.reset();
}

function moveSelectedCatalogItem(delta) {
  const index = catalog.findIndex((item) => item.id === selectedId);
  if (index < 0) return false;
  const nextIndex = index + delta;
  if (nextIndex < 0 || nextIndex >= catalog.length) return false;
  catalog = moveArrayItem(catalog, index, delta);
  renderList();
  fillEditor(selectedId);
  renderLayoutPreview();
  return true;
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  loginError.textContent = "";
  const formData = new FormData(loginForm);
  try {
    await api("/api/auth/login", {
      method: "POST",
      body: {
        sellerCode: formData.get("sellerCode"),
        password: formData.get("password")
      }
    });
    await bootstrapDashboard();
  } catch (error) {
    loginError.textContent = error.message;
  }
});

itemList.addEventListener("click", (event) => {
  const button = event.target.closest("[data-id]");
  if (!button) return;
  fillEditor(button.dataset.id);
});

editorForm.addEventListener("input", () => {
  renderPreview(readFormItem());
});

editorForm.elements.imageFile.addEventListener("change", async (event) => {
  const [file] = event.target.files;
  if (!file) return;
  if (!file.type.startsWith("image/")) {
    alert("Escolha um arquivo de imagem.");
    event.target.value = "";
    return;
  }
  if (file.size > 1400 * 1024) {
    alert("Essa imagem esta grande demais. Use uma imagem de ate 1,4 MB.");
    event.target.value = "";
    return;
  }
  editorForm.elements.image.value = await readImageFile(file);
  renderPreview(readFormItem());
});

editorForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const item = readFormItem();
  const index = catalog.findIndex((entry) => entry.id === item.id);
  if (index >= 0) {
    catalog[index] = item;
  } else {
    catalog.unshift(item);
  }
  selectedId = item.id;
  try {
    await persistCatalog("Alteracoes salvas");
  } catch (error) {
    alert(error.message);
  }
});

document.querySelector("[data-new-item]").addEventListener("click", () => {
  const item = {
    id: makeId("novo-item"),
    title: "Novo item",
    tag: "Catalogo",
    group: "Mesa",
    stock: "Consultar estoque",
    photoClass: "photo-center-table",
    image: "",
    description: "Descreva o produto para aparecer na pagina inicial.",
    details: [
      { label: "Medida", value: "Sob medida" },
      { label: "Uso ideal", value: "Ambientes internos" }
    ],
    visible: true,
    featured: false
  };
  catalog.unshift(item);
  selectedId = item.id;
  updateSummary();
  renderList();
  fillEditor(selectedId);
  renderLayoutPreview();
  flashText(saveStatus, "Item criado localmente. Salve para publicar.");
});

document.querySelector("[data-move-up]").addEventListener("click", async () => {
  if (!moveSelectedCatalogItem(-1)) return;
  try {
    await persistCatalog("Item reposicionado");
  } catch (error) {
    alert(error.message);
  }
});

document.querySelector("[data-move-down]").addEventListener("click", async () => {
  if (!moveSelectedCatalogItem(1)) return;
  try {
    await persistCatalog("Item reposicionado");
  } catch (error) {
    alert(error.message);
  }
});

document.querySelector("[data-delete]").addEventListener("click", async () => {
  const current = catalog.find((item) => item.id === selectedId);
  if (!current || !confirm(`Excluir "${current.title}" do catalogo?`)) return;
  catalog = catalog.filter((item) => item.id !== current.id);
  selectedId = catalog[0]?.id || "";
  try {
    await persistCatalog("Item excluido");
  } catch (error) {
    alert(error.message);
  }
});

document.querySelector("[data-reset]").addEventListener("click", async () => {
  if (!confirm("Restaurar o catalogo padrao?")) return;
  catalog = clone(defaults.catalog || []);
  selectedId = catalog[0]?.id || "";
  try {
    await persistCatalog("Catalogo restaurado");
  } catch (error) {
    alert(error.message);
  }
});

document.querySelector("[data-export]").addEventListener("click", async () => {
  const text = JSON.stringify(catalog, null, 2);
  if (await copyText(text)) {
    alert("JSON copiado para a area de transferencia.");
    return;
  }
  alert(text);
});

document.querySelector("[data-logout]").addEventListener("click", async () => {
  try {
    await api("/api/auth/logout", { method: "POST" });
  } finally {
    showLogin();
  }
});

searchInput.addEventListener("input", renderList);
saleSearch.addEventListener("input", renderSales);

sectionButtons.forEach((button) => {
  button.addEventListener("click", () => {
    const section = button.dataset.sectionButton;
    sectionButtons.forEach((entry) => entry.classList.toggle("is-active", entry === button));
    sectionPanels.forEach((panel) => panel.classList.toggle("is-active", panel.dataset.sectionPanel === section));
  });
});

tabButtons.forEach((button) => {
  button.addEventListener("click", () => {
    const tab = button.dataset.tabButton;
    tabButtons.forEach((entry) => entry.classList.toggle("is-active", entry === button));
    tabPanels.forEach((panel) => panel.classList.toggle("is-active", panel.dataset.tabPanel === tab));
  });
});

financeTabButtons.forEach((button) => {
  button.addEventListener("click", () => {
    const tab = button.dataset.financeTabButton;
    financeTabButtons.forEach((entry) => entry.classList.toggle("is-active", entry === button));
    financeTabPanels.forEach((panel) => panel.classList.toggle("is-active", panel.dataset.financeTabPanel === tab));
  });
});

settingsForm.addEventListener("input", (event) => {
  if (event.target.closest("[data-section-order-list]")) return;
  settings = collectSettingsFromForm();
  renderLayoutPreview();
});

sectionOrderList.addEventListener("click", (event) => {
  const button = event.target.closest("[data-section-move]");
  if (!button) return;
  const sectionId = button.dataset.sectionMove;
  const direction = Number(button.dataset.direction || 0);
  const index = settings.homeSectionsOrder.indexOf(sectionId);
  settings.homeSectionsOrder = moveArrayItem(settings.homeSectionsOrder, index, direction);
  renderSectionOrderEditor();
  renderLayoutPreview();
});

settingsForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  settings = collectSettingsFromForm();
  try {
    await persistSettings("Configuracoes salvas");
  } catch (error) {
    alert(error.message);
  }
});

document.querySelector("[data-reset-settings]").addEventListener("click", async () => {
  if (!confirm("Restaurar os textos padrao do site?")) return;
  settings = normalizeSettings(clone(defaults.settings || {}));
  try {
    await persistSettings("Textos restaurados");
  } catch (error) {
    alert(error.message);
  }
});

document.querySelector("[data-new-sale]").addEventListener("click", () => {
  const sale = {
    id: makeId("venda"),
    product: "Novo pedido",
    amount: 0,
    discount: 0,
    paymentMethod: "Pix",
    paymentStatus: "Pendente",
    date: new Date().toISOString().slice(0, 10),
    customer: "Novo cliente",
    document: "",
    phone: "",
    customerAddress: "",
    invoiceStatus: "Nao solicitada",
    invoiceNumber: "",
    notes: ""
  };
  sales.unshift(sale);
  selectedSaleId = sale.id;
  renderSales();
  fillSaleEditor(selectedSaleId);
  flashText(financeStatus, "Venda criada localmente. Salve para publicar.");
});

saleList.addEventListener("click", (event) => {
  const button = event.target.closest("[data-sale-id]");
  if (!button) return;
  fillSaleEditor(button.dataset.saleId);
});

saleForm.addEventListener("input", () => {
  renderReceipt(readSaleForm());
});

saleForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const sale = readSaleForm();
  const index = sales.findIndex((entry) => entry.id === sale.id);
  if (index >= 0) {
    sales[index] = sale;
  } else {
    sales.unshift(sale);
  }
  selectedSaleId = sale.id;
  try {
    await persistFinance("Venda salva");
  } catch (error) {
    alert(error.message);
  }
});

document.querySelector("[data-delete-sale]").addEventListener("click", async () => {
  const sale = sales.find((entry) => entry.id === selectedSaleId);
  if (!sale || !confirm(`Excluir venda de "${sale.customer}"?`)) return;
  sales = sales.filter((entry) => entry.id !== sale.id);
  selectedSaleId = sales[0]?.id || "";
  try {
    await persistFinance("Venda excluida");
  } catch (error) {
    alert(error.message);
  }
});

document.querySelector("[data-export-sale]").addEventListener("click", async () => {
  const text = JSON.stringify(readSaleForm(), null, 2);
  if (await copyText(text)) {
    alert("Dados da nota copiados.");
    return;
  }
  alert(text);
});

document.querySelector("[data-print-receipt]").addEventListener("click", () => {
  const printWindow = window.open("", "_blank");
  if (!printWindow) {
    alert("O navegador bloqueou a janela de impressao.");
    return;
  }
  printWindow.document.write(`<html><head><title>Recibo</title></head><body>${receiptPreview.innerHTML}</body></html>`);
  printWindow.document.close();
  printWindow.print();
});

async function init() {
  try {
    const session = await api("/api/auth/session");
    if (session.authenticated) {
      await bootstrapDashboard();
      return;
    }
  } catch {
    // segue para login
  }
  showLogin();
}

init();
