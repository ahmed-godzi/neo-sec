(() => {
  const root = document.documentElement;
  const storedTheme = localStorage.getItem('neo-theme');
  if (storedTheme) root.dataset.theme = storedTheme;
  document.getElementById('themeToggle')?.addEventListener('click', () => {
    root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
    localStorage.setItem('neo-theme', root.dataset.theme);
  });
  const sidebar = document.getElementById('sidebar');
  const scrim = document.getElementById('scrim');
  const closeMenu = () => { sidebar?.classList.remove('open'); scrim?.classList.remove('show'); };
  document.getElementById('menuToggle')?.addEventListener('click', () => { sidebar?.classList.toggle('open'); scrim?.classList.toggle('show'); });
  scrim?.addEventListener('click', closeMenu);
  document.querySelectorAll('.alert').forEach(alert => setTimeout(() => alert.remove(), 6000));
  if ('serviceWorker' in navigator) window.addEventListener('load', () => navigator.serviceWorker.register('/service-worker.js').catch(() => {}));
  const updateDashboard = async () => {
    if (!document.querySelector('[data-kpi]')) return;
    try {
      const response = await fetch('/api/dashboard', {headers: {'Accept':'application/json'}});
      if (!response.ok) return;
      const data = await response.json();
      document.querySelectorAll('[data-kpi]').forEach(node => { if (data[node.dataset.kpi] !== undefined) node.textContent = data[node.dataset.kpi]; });
    } catch (_) { /* Offline cache remains visible. */ }
  };
  setInterval(updateDashboard, 60000);
})();

