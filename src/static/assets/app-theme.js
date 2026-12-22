/* 在样式加载前决定深浅色，避免闪一下。默认浅色。 */
(function () {
  try { if (localStorage.getItem('theme') === 'dark') document.documentElement.dataset.theme = 'dark'; } catch (e) {}
})();
