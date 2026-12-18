/* 魔方幻影 · 登录页：异步登录与密码可见性切换 */
(() => {
  const form = document.getElementById("login-form");
  if (!form) return;
  const username = document.getElementById("username");
  const password = document.getElementById("password");
  const alertNode = document.getElementById("login-alert");
  const submit = document.getElementById("login-submit");
  const submitLabel = submit.querySelector(".login-submit__label");
  const toggle = document.getElementById("password-toggle");
  const nextInput = form.querySelector('input[name="next"]');
  let busy = false;

  const setAlert = (message) => {
    alertNode.textContent = message || "";
    alertNode.hidden = !message;
    alertNode.classList.toggle("is-error", Boolean(message));
  };

  const setBusy = (value) => {
    busy = value;
    submit.disabled = value;
    submitLabel.textContent = value ? "正在验证身份…" : "登录平台";
  };

  toggle.addEventListener("click", () => {
    const visible = password.type === "password";
    password.type = visible ? "text" : "password";
    toggle.classList.toggle("is-visible", visible);
    toggle.setAttribute("aria-pressed", String(visible));
    const label = visible ? "隐藏密码" : "显示密码";
    toggle.setAttribute("aria-label", label);
    toggle.title = label;
    password.focus({ preventScroll: true });
  });

  [username, password].forEach((input) => {
    input.addEventListener("input", () => {
      if (!alertNode.hidden) setAlert("");
    });
  });

  // 风险监测原型：三个业务视角演示账号，一键填入凭据（不自动提交）。
  const demoButtons = document.querySelectorAll("[data-login-demo]");
  const selectDemo = (button) => {
    demoButtons.forEach((item) => item.classList.toggle("is-selected", item === button));
    username.value = button.dataset.username || "";
    password.value = button.dataset.password || "";
    username.dispatchEvent(new Event("input", { bubbles: true }));
    password.dispatchEvent(new Event("input", { bubbles: true }));
    if (!alertNode.hidden) setAlert("");
    submit.focus({ preventScroll: true });
  };
  demoButtons.forEach((button) => {
    button.addEventListener("click", () => selectDemo(button));
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy) return;
    const account = username.value.trim();
    if (!account) {
      setAlert("请输入用户名。");
      username.focus();
      return;
    }
    const target = nextInput?.value || "/";
    setAlert("");
    setBusy(true);
    try {
      const response = await fetch(`/api/auth/login?next=${encodeURIComponent(target)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ username: account, password: password.value, next: target }),
      });
      let data = {};
      try {
        data = await response.json();
      } catch (_) {
        data = {};
      }
      if (!response.ok) {
        setAlert(data.detail || "登录失败，请稍后重试。");
        setBusy(false);
        if (password.value) {
          password.select();
        } else {
          password.focus();
        }
        return;
      }
      submitLabel.textContent = "登录成功，正在进入…";
      window.location.assign(data.redirect || "/");
    } catch (_) {
      setAlert("无法连接服务，请确认应用正在运行后重试。");
      setBusy(false);
    }
  });
})();
