/* 魔方幻影 · 系统设置 / 用户与权限管理（本地 RBAC 配置） */
(() => {
  const Phantom = window.Phantom;
  const bootNode = document.getElementById("access-bootstrap");
  if (!bootNode) return;
  const boot = JSON.parse(bootNode.textContent);
  const esc = Phantom.escape;
  const groups = boot.groups || [];
  const permissionTotal = Number(boot.permission_total || 0);
  let users = boot.users || [];
  let roles = boot.roles || [];
  let selectedRoleId = roles[0]?.id || null;
  let editingUserId = null;
  let activeTab = window.location.hash === "#roles" ? "roles" : "users";
  const canManageUsers = Boolean(boot.can_manage_users);
  const canManageRoles = Boolean(boot.can_manage_roles);

  const ROLE_TONES = {
    "super-admin": "violet",
    "ontology-engineer": "cyan",
    "business-analyst": "green",
  };
  const roleTone = (roleId) => ROLE_TONES[roleId] || "amber";

  const userSearch = document.getElementById("user-search");
  const roleFilter = document.getElementById("user-role-filter");
  const statusFilter = document.getElementById("user-status-filter");
  const usersTbody = document.getElementById("users-tbody");
  const usersTableWrap = document.getElementById("users-table-wrap");
  const usersEmpty = document.getElementById("users-empty");
  const usersResultCount = document.getElementById("users-result-count");
  const rolesList = document.getElementById("roles-list");
  const roleDetail = document.getElementById("role-detail");
  const newUserBtn = document.getElementById("new-user-btn");
  const newRoleBtn = document.getElementById("new-role-btn");

  const userDialog = document.getElementById("user-dialog");
  const userForm = document.getElementById("user-form");
  const userFormStatus = document.getElementById("user-form-status");
  const userSubmit = document.getElementById("user-submit");
  const userDisplayName = document.getElementById("user-display-name");
  const userUsername = document.getElementById("user-username");
  const userEmail = document.getElementById("user-email");
  const userRole = document.getElementById("user-role");
  const userStatus = document.getElementById("user-status");
  const userPassword = document.getElementById("user-password");
  const userPasswordHint = document.getElementById("user-password-hint");
  const userPasswordClearWrap = document.getElementById("user-password-clear-wrap");
  const userPasswordClear = document.getElementById("user-password-clear");

  const roleDialog = document.getElementById("role-dialog");
  const roleCreateForm = document.getElementById("role-create-form");
  const roleCreateStatus = document.getElementById("role-create-status");
  const roleCreateSubmit = document.getElementById("role-create-submit");
  const roleNewName = document.getElementById("role-new-name");
  const roleNewDescription = document.getElementById("role-new-description");

  const setStatus = (node, message, type = "") => {
    if (!node) return;
    node.textContent = message;
    node.className = `form-status ${type ? `is-${type}` : ""}`;
  };

  const formatTime = (value) => {
    if (!value) return "—";
    return String(value).replace("T", " ").slice(0, 16);
  };

  const avatarText = (user) => {
    const source = String(user.display_name || user.username || "?").trim();
    return Array.from(source)[0]?.toUpperCase() || "?";
  };

  /* ------------------------------------------------------------------
     概览与标签切换
     ------------------------------------------------------------------ */

  const renderKpis = () => {
    const active = users.filter((user) => user.status === "active").length;
    const disabled = users.length - active;
    const customRoles = roles.filter((role) => !role.builtin).length;
    document.getElementById("kpi-users-total").textContent = String(users.length);
    document.getElementById("kpi-users-active").textContent = String(active);
    document.getElementById("kpi-users-disabled-note").textContent = `${disabled} 名已停用`;
    document.getElementById("kpi-roles-total").textContent = String(roles.length);
    document.getElementById("kpi-roles-note").textContent = `${customRoles} 个自定义角色`;
    document.getElementById("kpi-permissions-total").textContent = String(permissionTotal);
    document.getElementById("tab-users-count").textContent = String(users.length);
    document.getElementById("tab-roles-count").textContent = String(roles.length);
  };

  const syncTopActions = () => {
    newUserBtn.hidden = activeTab !== "users" || !canManageUsers;
    newRoleBtn.hidden = activeTab !== "roles" || !canManageRoles;
  };

  const setTab = (tab, { updateHash = true } = {}) => {
    activeTab = tab === "roles" ? "roles" : "users";
    document.querySelectorAll("[data-access-tab]").forEach((button) => {
      const selected = button.dataset.accessTab === activeTab;
      button.classList.toggle("is-active", selected);
      button.setAttribute("aria-selected", String(selected));
    });
    const pairs = [
      ["access-pane-users", activeTab === "users"],
      ["access-pane-roles", activeTab === "roles"],
    ];
    pairs.forEach(([id, visible]) => {
      const pane = document.getElementById(id);
      pane.hidden = !visible;
      pane.classList.toggle("is-active", visible);
    });
    syncTopActions();
    if (updateHash) {
      const target = activeTab === "roles" ? "#roles" : `${window.location.pathname}${window.location.search}`;
      window.history.replaceState(null, "", target);
    }
  };

  document.querySelectorAll("[data-access-tab]").forEach((button) => {
    button.addEventListener("click", () => setTab(button.dataset.accessTab));
  });
  window.addEventListener("hashchange", () => {
    setTab(window.location.hash === "#roles" ? "roles" : "users", { updateHash: false });
  });

  /* ------------------------------------------------------------------
     用户列表、筛选与操作
     ------------------------------------------------------------------ */

  const filteredUsers = () => {
    const query = userSearch.value.trim().toLowerCase();
    const roleId = roleFilter.value;
    const status = statusFilter.value;
    return users.filter((user) => {
      if (roleId && user.role_id !== roleId) return false;
      if (status && user.status !== status) return false;
      if (!query) return true;
      return [user.username, user.display_name, user.email, user.role_name]
        .map((value) => String(value || "").toLowerCase())
        .some((value) => value.includes(query));
    });
  };

  const renderUsers = () => {
    const list = filteredUsers();
    usersResultCount.textContent = list.length === users.length
      ? `共 ${users.length} 位用户`
      : `显示 ${list.length} / ${users.length} 位用户`;
    usersTbody.innerHTML = list.map((user) => {
      const isActive = user.status === "active";
      const toggleLabel = isActive ? "停用" : "启用";
      const actions = canManageUsers
        ? `<div class="access-actions">
              <button type="button" class="access-action" data-user-action="edit" data-user-id="${esc(user.id)}" aria-label="编辑 ${esc(user.display_name)}">编辑</button>
              <button type="button" class="access-action" data-user-action="toggle" data-user-id="${esc(user.id)}" aria-label="${toggleLabel} ${esc(user.display_name)}">${toggleLabel}</button>
              <button type="button" class="access-action access-action--danger" data-user-action="delete" data-user-id="${esc(user.id)}" aria-label="删除 ${esc(user.display_name)}">删除</button>
            </div>`
        : '<span class="access-readonly">只读</span>';
      return `
        <tr data-user-id="${esc(user.id)}">
          <td>
            <div class="access-user">
              <span class="access-avatar${isActive ? "" : " is-off"}" aria-hidden="true">${esc(avatarText(user))}</span>
              <span class="access-user__text">
                <strong>${esc(user.display_name)}</strong>
                <small>@${esc(user.username)}</small>
              </span>
            </div>
          </td>
          <td class="access-email">${esc(user.email || "—")}</td>
          <td><span class="role-chip role-chip--${roleTone(user.role_id)}">${esc(user.role_name)}</span></td>
          <td>
            <span class="status-badge status-badge--${isActive ? "active" : "disabled"}">
              <i aria-hidden="true"></i>${isActive ? "启用" : "已停用"}
            </span>
          </td>
          <td class="access-time">${esc(formatTime(user.created_at))}</td>
          <td>${actions}</td>
        </tr>`;
    }).join("");
    usersTableWrap.hidden = list.length === 0;
    usersEmpty.hidden = list.length !== 0;
    usersEmpty.textContent = users.length
      ? "没有符合筛选条件的用户，试试调整关键词或重置筛选。"
      : (canManageUsers ? "还没有用户，点击「新建用户」添加第一位成员。" : "还没有用户。");
  };

  const syncRoleFilterOptions = () => {
    const current = roleFilter.value;
    roleFilter.innerHTML = '<option value="">全部角色</option>' + roles
      .map((role) => `<option value="${esc(role.id)}">${esc(role.name)}</option>`)
      .join("");
    roleFilter.value = roles.some((role) => role.id === current) ? current : "";
  };

  userSearch.addEventListener("input", renderUsers);
  roleFilter.addEventListener("change", renderUsers);
  statusFilter.addEventListener("change", renderUsers);
  document.getElementById("clear-user-filters").addEventListener("click", () => {
    userSearch.value = "";
    roleFilter.value = "";
    statusFilter.value = "";
    renderUsers();
    userSearch.focus();
  });

  const userPayload = (user) => ({
    username: user.username,
    display_name: user.display_name,
    email: user.email || "",
    role_id: user.role_id,
    status: user.status,
  });

  usersTbody.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-user-action]");
    if (!button || !canManageUsers) return;
    const user = users.find((item) => item.id === button.dataset.userId);
    if (!user) return;
    const action = button.dataset.userAction;
    if (action === "edit") {
      openUserDialog(user);
      return;
    }
    if (action === "toggle") {
      const nextStatus = user.status === "active" ? "disabled" : "active";
      const verb = nextStatus === "disabled" ? "停用" : "启用";
      if (!window.confirm(`确定${verb}用户「${user.display_name}」？`)) return;
      button.disabled = true;
      try {
        await Phantom.api(`/api/users/${encodeURIComponent(user.id)}`, {
          method: "PUT",
          body: JSON.stringify(userPayload({ ...user, status: nextStatus })),
        });
        await refresh();
        Phantom.toast(`已${verb}用户「${user.display_name}」`);
      } catch (error) {
        button.disabled = false;
        Phantom.toast(error.message, "error");
      }
      return;
    }
    if (action === "delete") {
      if (!window.confirm(`确定删除用户「${user.display_name}」（${user.username}）？删除后不可恢复。`)) return;
      button.disabled = true;
      try {
        await Phantom.api(`/api/users/${encodeURIComponent(user.id)}`, { method: "DELETE" });
        await refresh();
        Phantom.toast(`已删除用户「${user.display_name}」`);
      } catch (error) {
        button.disabled = false;
        Phantom.toast(error.message, "error");
      }
    }
  });

  /* ------------------------------------------------------------------
     用户弹窗（新建 / 编辑）
     ------------------------------------------------------------------ */

  const openUserDialog = (user = null) => {
    if (!canManageUsers) return;
    editingUserId = user?.id || null;
    document.getElementById("user-dialog-eyebrow").textContent = user ? `EDIT USER · ${user.id}` : "NEW USER";
    document.getElementById("user-dialog-title").textContent = user ? "编辑用户" : "新建用户";
    userRole.innerHTML = roles
      .map((role) => `<option value="${esc(role.id)}">${esc(role.name)}</option>`)
      .join("");
    userDisplayName.value = user?.display_name || "";
    userUsername.value = user?.username || "";
    userEmail.value = user?.email || "";
    userPassword.value = "";
    userPassword.disabled = false;
    userPasswordClear.checked = false;
    userPasswordClearWrap.hidden = !user;
    userRole.value = user?.role_id && roles.some((role) => role.id === user.role_id)
      ? user.role_id
      : (roles[0]?.id || "");
    userStatus.value = user?.status || "active";
    if (user) {
      const hasPassword = Boolean(user.has_password);
      userPassword.placeholder = hasPassword ? "留空保留当前密码" : "留空保持未设置状态";
      userPasswordHint.textContent = hasPassword
        ? "已设置登录密码。留空保留当前密码；输入新密码可重置，或勾选下方设为空密码。"
        : "该用户尚未设置登录密码，暂时无法登录。输入新密码后启用登录，或勾选下方设为空密码。";
      document.getElementById("user-dialog-hint").textContent = "修改后立即写入本地 SQLite；密码只保存为不可逆哈希。";
    } else {
      userPassword.placeholder = "留空表示使用空密码";
      userPasswordHint.textContent = "留空表示使用空密码，可直接登录；密码只保存为不可逆哈希。";
      document.getElementById("user-dialog-hint").textContent = "新用户创建后即可使用此用户名和密码登录。";
    }
    setStatus(userFormStatus, "");
    userSubmit.disabled = false;
    userSubmit.textContent = user ? "保存修改" : "创建用户";
    if (typeof userDialog.showModal === "function") userDialog.showModal();
    else userDialog.setAttribute("open", "");
    window.requestAnimationFrame(() => userDisplayName.focus());
  };

  document.querySelectorAll("[data-close-user-dialog]").forEach((button) => {
    button.addEventListener("click", () => userDialog.close());
  });
  userDialog.addEventListener("click", (event) => {
    if (event.target === userDialog) userDialog.close();
  });
  userPasswordClear.addEventListener("change", () => {
    userPassword.disabled = userPasswordClear.checked;
    if (userPasswordClear.checked) userPassword.value = "";
    else userPassword.focus();
  });
  newUserBtn.addEventListener("click", () => openUserDialog(null));

  userForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!userForm.reportValidity()) return;
    const payload = {
      username: userUsername.value.trim(),
      display_name: userDisplayName.value.trim(),
      email: userEmail.value.trim(),
      role_id: userRole.value,
      status: userStatus.value,
    };
    const editingId = editingUserId;
    if (!editingId) {
      // 新建时即使留空也显式提交空密码，便于管理员立即用该账号登录。
      payload.password = userPassword.value;
    } else if (userPasswordClear.checked) {
      payload.password = "";
    } else if (userPassword.value) {
      payload.password = userPassword.value;
    }
    setStatus(userFormStatus, editingId ? "保存中…" : "创建中…");
    Phantom.setBusy(userSubmit, true, editingId ? "保存中…" : "创建中…");
    try {
      await Phantom.api(
        editingId ? `/api/users/${encodeURIComponent(editingId)}` : "/api/users",
        { method: editingId ? "PUT" : "POST", body: JSON.stringify(payload) },
      );
      userDialog.close();
      await refresh();
      Phantom.toast(editingId ? "用户已更新" : "用户已创建");
    } catch (error) {
      setStatus(userFormStatus, error.message, "error");
    } finally {
      Phantom.setBusy(userSubmit, false);
      userSubmit.textContent = editingId ? "保存修改" : "创建用户";
    }
  });

  /* ------------------------------------------------------------------
     角色目录与权限矩阵
     ------------------------------------------------------------------ */

  const renderRoleList = () => {
    if (!roles.length) {
      rolesList.innerHTML = '<div class="empty empty--sm">还没有角色，点击「新建」创建。</div>';
      return;
    }
    rolesList.innerHTML = roles.map((role) => {
      const selected = role.id === selectedRoleId;
      const count = (role.permissions || []).length;
      return `
        <button type="button" class="role-card${selected ? " is-active" : ""}" data-role-id="${esc(role.id)}" aria-pressed="${selected}">
          <span class="role-card__emblem role-card__emblem--${roleTone(role.id)}" aria-hidden="true">
            <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><use href="#i-shield"></use></svg>
          </span>
          <span class="role-card__body">
            <strong>${esc(role.name)}</strong>
            <small>${esc(role.description || "暂无描述")}</small>
            <span class="role-card__meta">${Number(role.user_count || 0)} 位用户 · ${count} 项权限 · ${role.builtin ? "内置" : "自定义"}</span>
          </span>
          <span class="role-card__arrow" aria-hidden="true">›</span>
        </button>`;
    }).join("");
  };

  const permissionGroupHtml = (group, selected, locked) => {
    const items = group.items || [];
    const chosen = items.filter((item) => selected.has(item.key)).length;
    const disabled = locked || !canManageRoles;
    return `
      <section class="permission-group" aria-label="${esc(group.label)}权限">
        <header class="permission-group__head">
          <strong>${esc(group.label)}</strong>
          <small><span data-group-count="${esc(group.key)}">${chosen}</span> / ${items.length}</small>
        </header>
        <div class="permission-items">
          ${items.map((item) => `
            <label class="permission-item${disabled ? " is-locked" : ""}">
              <input type="checkbox" class="perm-check" value="${esc(item.key)}" data-group="${esc(group.key)}" ${selected.has(item.key) ? "checked" : ""} ${disabled ? "disabled" : ""}>
              <span class="permission-item__text">
                <strong>${esc(item.label)}</strong>
                <small>${esc(item.description)}</small>
              </span>
            </label>`).join("")}
        </div>
      </section>`;
  };

  // 两列按功能域分组排布：左列偏使用与数据，右列偏建模与系统管理。
  // 每列独立纵向排列，避免短分组与长分组同行时留下大段空白。
  const permissionColumnsHtml = (selected, locked) => {
    const layout = [["workspace", "data"], ["ontology", "system"]];
    const byKey = new Map(groups.map((group) => [group.key, group]));
    const used = new Set(layout.flat());
    const columns = layout.map((keys) => keys.map((key) => byKey.get(key)).filter(Boolean));
    const rest = groups.filter((group) => !used.has(group.key));
    if (rest.length) columns[columns.length - 1].push(...rest);
    return `
      <div class="permission-columns">
        ${columns.map((column) => `
          <div class="permission-column">
            ${column.map((group) => permissionGroupHtml(group, selected, locked)).join("")}
          </div>`).join("")}
      </div>`;
  };

  const renderRoleDetail = () => {
    const role = roles.find((item) => item.id === selectedRoleId) || null;
    if (!role) {
      roleDetail.innerHTML = `
        <div class="empty access-role-empty">
          <span class="empty__icon">◇</span>
          <h2>选择一个角色查看权限</h2>
          <p>左侧角色目录列出内置与自定义角色；也可以新建角色后为其配置功能权限。</p>
        </div>`;
      return;
    }
    const locked = role.id === "super-admin";
    const readOnly = !canManageRoles;
    const allKeys = groups.flatMap((group) => (group.items || []).map((item) => item.key));
    const selected = new Set(locked ? allKeys : (role.permissions || []));
    roleDetail.innerHTML = `
      <form class="role-detail-form" id="role-form" data-role-id="${esc(role.id)}">
        <header class="role-detail-head">
          <div class="role-detail-identity">
            <div class="role-detail-title">
              <h3>${esc(role.name)}</h3>
              <span class="tag ${role.builtin ? "tag--violet" : "tag--cyan"}">${role.builtin ? "内置角色" : "自定义角色"}</span>
              ${locked ? '<span class="tag tag--amber">全权限</span>' : ""}
            </div>
            <div class="role-detail-meta">
              <code>${esc(role.id)}</code>
              <span>${Number(role.user_count || 0)} 位用户正在使用</span>
            </div>
          </div>
          ${role.builtin || readOnly ? "" : '<button type="button" class="btn btn--ghost btn--sm access-role-delete" data-role-action="delete">删除角色</button>'}
        </header>

        <div class="role-meta-grid">
          <label class="field">
            <span>角色名称</span>
            <input id="role-name" type="text" required maxlength="30" autocomplete="off" value="${esc(role.name)}"${readOnly ? " disabled" : ""}>
          </label>
          <label class="field">
            <span>角色描述</span>
            <textarea id="role-description" rows="2" maxlength="240" placeholder="说明该角色的职责与适用范围"${readOnly ? " disabled" : ""}>${esc(role.description || "")}</textarea>
          </label>
        </div>

        <section class="permissions">
          <div class="permissions-head">
            <div>
              <p class="panel__eyebrow">PERMISSION MATRIX</p>
              <h4>功能权限 <span class="permission-summary">已选 <b id="permission-count">${selected.size}</b> / ${permissionTotal}</span></h4>
            </div>
            <div class="permissions-head__actions">
              ${readOnly
                ? '<span class="permission-lock">当前账号仅可查看角色与权限</span>'
                : locked
                  ? '<span class="permission-lock">内置超级管理员始终拥有全部权限</span>'
                  : '<button type="button" class="btn btn--ghost btn--sm" data-role-action="select-all">全选</button><button type="button" class="btn btn--ghost btn--sm" data-role-action="clear">清空</button>'}
            </div>
          </div>
          ${permissionColumnsHtml(selected, locked)}
        </section>

        ${readOnly ? "" : `
          <div class="form-actions role-form-actions">
            <button type="submit" class="btn btn--primary">保存角色权限</button>
            <span class="form-status" id="role-status" role="status" aria-live="polite"></span>
          </div>`}
      </form>`;
  };

  const updatePermissionCounts = (form) => {
    if (!form) return;
    const checks = Array.from(form.querySelectorAll(".perm-check"));
    const countNode = form.querySelector("#permission-count");
    if (countNode) countNode.textContent = String(checks.filter((input) => input.checked).length);
    const groupCounts = {};
    checks.forEach((input) => {
      groupCounts[input.dataset.group] = (groupCounts[input.dataset.group] || 0) + (input.checked ? 1 : 0);
    });
    form.querySelectorAll("[data-group-count]").forEach((node) => {
      node.textContent = String(groupCounts[node.dataset.groupCount] || 0);
    });
  };

  rolesList.addEventListener("click", (event) => {
    const card = event.target.closest("[data-role-id]");
    if (!card) return;
    selectedRoleId = card.dataset.roleId;
    renderRoleList();
    renderRoleDetail();
  });

  roleDetail.addEventListener("change", (event) => {
    const form = event.target.closest("#role-form");
    if (form) updatePermissionCounts(form);
  });

  roleDetail.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-role-action]");
    if (!button || !canManageRoles) return;
    const form = roleDetail.querySelector("#role-form");
    if (!form) return;
    const action = button.dataset.roleAction;
    if (action === "select-all" || action === "clear") {
      form.querySelectorAll(".perm-check").forEach((input) => {
        input.checked = action === "select-all";
      });
      updatePermissionCounts(form);
      return;
    }
    if (action === "delete") {
      const role = roles.find((item) => item.id === form.dataset.roleId);
      if (!role) return;
      if (!window.confirm(`确定删除角色「${role.name}」？删除后不可恢复。`)) return;
      button.disabled = true;
      try {
        await Phantom.api(`/api/roles/${encodeURIComponent(role.id)}`, { method: "DELETE" });
        selectedRoleId = null;
        await refresh();
        Phantom.toast(`已删除角色「${role.name}」`);
      } catch (error) {
        button.disabled = false;
        Phantom.toast(error.message, "error");
      }
    }
  });

  roleDetail.addEventListener("submit", async (event) => {
    const form = event.target.closest("#role-form");
    if (!form) return;
    event.preventDefault();
    if (!canManageRoles) return;
    if (!form.reportValidity()) return;
    const roleId = form.dataset.roleId;
    const statusNode = form.querySelector("#role-status");
    const payload = {
      name: form.querySelector("#role-name").value.trim(),
      description: form.querySelector("#role-description").value.trim(),
      permissions: Array.from(form.querySelectorAll(".perm-check:checked")).map((input) => input.value),
    };
    if (!payload.name) {
      setStatus(statusNode, "角色名称不能为空。", "error");
      form.querySelector("#role-name").focus();
      return;
    }
    const submitButton = form.querySelector('button[type="submit"]');
    setStatus(statusNode, "保存中…");
    Phantom.setBusy(submitButton, true, "保存中…");
    try {
      const saved = await Phantom.api(`/api/roles/${encodeURIComponent(roleId)}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      selectedRoleId = saved.id;
      await refresh();
      const nextStatus = roleDetail.querySelector("#role-status");
      setStatus(nextStatus, "角色名称、描述与权限已保存。", "ok");
      Phantom.toast("角色权限已保存");
    } catch (error) {
      setStatus(statusNode, error.message, "error");
    } finally {
      if (submitButton.isConnected) Phantom.setBusy(submitButton, false);
    }
  });

  /* ------------------------------------------------------------------
     新建角色
     ------------------------------------------------------------------ */

  const openRoleDialog = () => {
    if (!canManageRoles) return;
    roleCreateForm.reset();
    setStatus(roleCreateStatus, "");
    roleCreateSubmit.disabled = false;
    roleCreateSubmit.textContent = "创建角色";
    if (typeof roleDialog.showModal === "function") roleDialog.showModal();
    else roleDialog.setAttribute("open", "");
    window.requestAnimationFrame(() => roleNewName.focus());
  };

  document.querySelectorAll(".js-new-role").forEach((button) => {
    button.addEventListener("click", openRoleDialog);
  });
  document.querySelectorAll("[data-close-role-dialog]").forEach((button) => {
    button.addEventListener("click", () => roleDialog.close());
  });
  roleDialog.addEventListener("click", (event) => {
    if (event.target === roleDialog) roleDialog.close();
  });

  roleCreateForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!canManageRoles) return;
    if (!roleCreateForm.reportValidity()) return;
    const payload = {
      name: roleNewName.value.trim(),
      description: roleNewDescription.value.trim(),
      permissions: [],
    };
    setStatus(roleCreateStatus, "创建中…");
    Phantom.setBusy(roleCreateSubmit, true, "创建中…");
    try {
      const saved = await Phantom.api("/api/roles", { method: "POST", body: JSON.stringify(payload) });
      roleDialog.close();
      selectedRoleId = saved.id;
      await refresh();
      setTab("roles");
      Phantom.toast("角色已创建，请在权限矩阵中勾选功能权限");
    } catch (error) {
      setStatus(roleCreateStatus, error.message, "error");
    } finally {
      Phantom.setBusy(roleCreateSubmit, false);
      roleCreateSubmit.textContent = "创建角色";
    }
  });

  /* ------------------------------------------------------------------
     公共刷新
     ------------------------------------------------------------------ */

  const renderAll = () => {
    syncRoleFilterOptions();
    renderKpis();
    renderUsers();
    renderRoleList();
    renderRoleDetail();
    syncTopActions();
  };

  const refresh = async () => {
    const [userData, roleData] = await Promise.all([
      Phantom.api("/api/users"),
      Phantom.api("/api/roles"),
    ]);
    users = userData.items || [];
    roles = roleData.items || [];
    if (!roles.some((role) => role.id === selectedRoleId)) {
      selectedRoleId = roles[0]?.id || null;
    }
    renderAll();
  };

  renderAll();
  setTab(activeTab, { updateHash: false });
})();
