const header = document.querySelector("[data-header]");

let headerTicking = false;

const updateHeader = () => {
  headerTicking = false;
  header?.classList.toggle("is-scrolled", window.scrollY > 24);
};

const requestHeaderUpdate = () => {
  if (headerTicking) return;
  headerTicking = true;
  window.requestAnimationFrame(updateHeader);
};

updateHeader();
window.addEventListener("scroll", requestHeaderUpdate, { passive: true });
