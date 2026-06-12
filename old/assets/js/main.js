const header = document.querySelector('[data-header]');
const catalogGrid = document.querySelector('.catalog-grid');

const updateHeader = () => {
  header?.classList.toggle('is-scrolled', window.scrollY > 24);
};

updateHeader();
window.addEventListener('scroll', updateHeader, { passive: true });

const escapeText = (value = "") => String(value).replace(/[&<>"']/g, (char) => ({
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#039;"
}[char]));

const getWhatsappNumber = () => String(getSettings().whatsapp || "5538988036453").replace(/\D/g, "");

const buildWhatsAppLink = (title) => {
  const text = `Ola, quero orcamento de ${title}`;
  return `https://wa.me/${getWhatsappNumber()}?text=${encodeURIComponent(text)}`;
};

const getCatalogItems = () => {
  const defaults = window.RAIZ_DEFAULT_CATALOG || [];
  const storageKey = window.RAIZ_CATALOG_STORAGE_KEY || "raizCatalogo";

  try {
    const stored = JSON.parse(localStorage.getItem(storageKey));
    return Array.isArray(stored) ? stored : defaults;
  } catch {
    return defaults;
  }
};

const getSettings = () => {
  const defaults = window.RAIZ_DEFAULT_SETTINGS || {};
  const settingsKey = window.RAIZ_SETTINGS_STORAGE_KEY || "raizConfiguracoes";

  try {
    return { ...defaults, ...JSON.parse(localStorage.getItem(settingsKey)) };
  } catch {
    return defaults;
  }
};

const applySettings = () => {
  const settings = getSettings();
  document.querySelectorAll("[data-setting]").forEach((element) => {
    const key = element.dataset.setting;
    if (key === "footerAddress") {
      element.textContent = settings.address?.replace(", 39400-141, Brasil.", ".") || element.textContent;
      return;
    }
    if (settings[key]) element.textContent = settings[key];
  });

  document.querySelectorAll('a[href^="https://wa.me/"]').forEach((link) => {
    if (!settings.whatsapp) return;
    const url = new URL(link.href);
    url.pathname = `/${getWhatsappNumber()}`;
    link.href = url.toString();
  });

  document.querySelectorAll('a[href*="instagram.com"]').forEach((link) => {
    if (settings.instagram) link.href = settings.instagram;
  });

  document.querySelectorAll("[data-maps-link]").forEach((link) => {
    if (!settings.address) return;
    link.href = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(settings.address)}`;
  });

  const openStatus = document.querySelector("[data-open-status]");
  const statusDot = document.querySelector(".contact-details .status-dot");
  if (openStatus) {
    const now = new Date();
    const day = now.getDay();
    const hour = now.getHours() + now.getMinutes() / 60;
    const isOpen = (day >= 1 && day <= 5 && hour >= 8 && hour < 18) || (day === 6 && hour >= 8 && hour < 12);
    openStatus.textContent = isOpen ? "Aberta agora" : "Fechada agora";
    statusDot?.classList.toggle("is-closed", !isOpen);
  }
};

const renderCatalog = () => {
  if (!catalogGrid || !window.RAIZ_DEFAULT_CATALOG) return;

  const items = getCatalogItems()
    .filter((item) => item.visible !== false)
    .sort((a, b) => Number(b.featured === true) - Number(a.featured === true));

  catalogGrid.innerHTML = items.map((item) => {
    const photoStyle = item.image ? ` style="background-image: linear-gradient(180deg, rgba(11, 10, 9, 0.03), rgba(11, 10, 9, 0.32)), url('${escapeText(item.image)}')"` : "";
    const photoClass = item.image ? "" : ` ${escapeText(item.photoClass || "photo-center-table")}`;
    const details = (item.details || []).filter((detail) => detail.label || detail.value).map((detail) => `
              <div><dt>${escapeText(detail.label)}</dt><dd>${escapeText(detail.value)}</dd></div>`).join("");
    const stock = item.stock ? `<span class="catalog-stock">${escapeText(item.stock)}</span>` : "";

    return `
        <article class="catalog-card">
          <div class="catalog-photo${photoClass}" aria-label="${escapeText(item.title)}"${photoStyle}></div>
          <div class="catalog-info">
            <span class="catalog-tag">${escapeText(item.tag)}</span>
            ${item.featured ? '<span class="catalog-featured">Destaque</span>' : ""}
            <h3>${escapeText(item.title)}</h3>
            <p>${escapeText(item.description)}</p>
            ${stock}
            <dl>${details}</dl>
            <a class="catalog-link" href="${buildWhatsAppLink(item.title)}" target="_blank" rel="noopener">Orcar esta peca</a>
          </div>
        </article>`;
  }).join("");
};

renderCatalog();
applySettings();
