/* 魔方幻影 · 应用外壳：左侧导航折叠、分组展开与移动端抽屉 */
(() => {
  const root = document.documentElement;
  const sidebar = document.getElementById("app-sidebar");
  const toggle = document.getElementById("sidebar-toggle");
  const menuButton = document.getElementById("mobile-menu-btn");
  const scrim = document.getElementById("app-scrim");
  if (!sidebar || !toggle || !menuButton || !scrim) return;

  const STORAGE_KEY = "phantom.sidebar.collapsed";
  const mobileQuery = window.matchMedia("(max-width: 1180px)");
  let previousFocus = null;

  const isMobile = () => mobileQuery.matches;
  const isCollapsed = () => root.dataset.sidebar === "collapsed";
  const drawerIsOpen = () => sidebar.classList.contains("is-open");

  const rememberCollapsed = (collapsed) => {
    try {
      window.localStorage.setItem(STORAGE_KEY, collapsed ? "1" : "0");
    } catch (_) {
      /* 隐私模式下 localStorage 可能不可写，折叠状态仍在本次页面会话内生效。 */
    }
  };

  const syncToggle = () => {
    const drawerOpen = drawerIsOpen();
    if (isMobile()) {
      toggle.setAttribute("aria-label", "关闭导航菜单");
      toggle.title = "关闭导航菜单";
      toggle.setAttribute("aria-expanded", String(drawerOpen));
    } else {
      const collapsed = isCollapsed();
      const label = collapsed ? "展开侧栏" : "收起侧栏";
      toggle.setAttribute("aria-label", label);
      toggle.title = label;
      toggle.setAttribute("aria-expanded", String(!collapsed));
    }
    menuButton.setAttribute("aria-expanded", String(drawerOpen));
  };

  const setCollapsed = (collapsed) => {
    if (collapsed) {
      root.dataset.sidebar = "collapsed";
    } else {
      delete root.dataset.sidebar;
    }
    rememberCollapsed(collapsed);
    syncToggle();
  };

  const openDrawer = () => {
    if (!isMobile() || drawerIsOpen()) return;
    previousFocus = document.activeElement;
    sidebar.classList.add("is-open");
    scrim.classList.add("is-visible");
    document.body.classList.add("sidebar-open");
    syncToggle();
    window.requestAnimationFrame(() => {
      toggle.focus({ preventScroll: true });
      if (document.activeElement !== toggle) {
        window.setTimeout(() => {
          if (drawerIsOpen()) toggle.focus({ preventScroll: true });
        }, 40);
      }
    });
  };

  const closeDrawer = ({ restoreFocus = true } = {}) => {
    if (!drawerIsOpen()) return;
    sidebar.classList.remove("is-open");
    scrim.classList.remove("is-visible");
    document.body.classList.remove("sidebar-open");
    syncToggle();
    if (
      restoreFocus &&
      previousFocus &&
      previousFocus.isConnected &&
      typeof previousFocus.focus === "function"
    ) {
      previousFocus.focus({ preventScroll: true });
    }
    previousFocus = null;
  };

  toggle.addEventListener("click", () => {
    if (isMobile()) {
      closeDrawer();
      return;
    }
    setCollapsed(!isCollapsed());
  });

  menuButton.addEventListener("click", openDrawer);
  scrim.addEventListener("click", () => closeDrawer());

  document.addEventListener("keydown", (event) => {
    if (!isMobile() || !drawerIsOpen()) return;
    if (event.key === "Escape") {
      event.preventDefault();
      closeDrawer();
      return;
    }
    if (event.key !== "Tab") return;
    const focusable = Array.from(
      sidebar.querySelectorAll('a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])'),
    ).filter((node) => node.getClientRects().length > 0);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    const active = document.activeElement;
    if (!sidebar.contains(active)) {
      event.preventDefault();
      first.focus();
    } else if (event.shiftKey && active === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && active === last) {
      event.preventDefault();
      first.focus();
    }
  });

  sidebar.querySelectorAll("[data-sidebar-group]").forEach((group) => {
    const groupToggle = group.querySelector(".sidebar-group__toggle");
    const groupItems = group.querySelector(".sidebar-group__items");
    if (!groupToggle) return;
    const setGroupOpen = (open) => {
      group.classList.toggle("is-open", open);
      groupToggle.setAttribute("aria-expanded", String(open));
      if (groupItems) groupItems.inert = !open;
    };
    // 服务端默认展开；同步 inert，避免键盘聚焦到被折叠收起的分组子项。
    setGroupOpen(group.classList.contains("is-open"));
    groupToggle.addEventListener("click", () => {
      if (!isMobile() && isCollapsed()) {
        // 窄轨模式下点击任一分类：先展开侧栏，再展示其子导航。
        setCollapsed(false);
        setGroupOpen(true);
        return;
      }
      setGroupOpen(!group.classList.contains("is-open"));
    });
  });

  const handleViewportChange = () => {
    if (!isMobile()) {
      // 回到桌面尺寸时，移动端抽屉不保留打开状态。
      sidebar.classList.remove("is-open");
      scrim.classList.remove("is-visible");
      document.body.classList.remove("sidebar-open");
      previousFocus = null;
    }
    syncToggle();
  };

  if (typeof mobileQuery.addEventListener === "function") {
    mobileQuery.addEventListener("change", handleViewportChange);
  } else if (typeof mobileQuery.addListener === "function") {
    mobileQuery.addListener(handleViewportChange);
  }
  syncToggle();
})();
