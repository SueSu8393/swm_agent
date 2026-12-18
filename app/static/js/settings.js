/* 魔方幻影 · 设置页：模型接入与运行时信息 */
(() => {
  const Phantom = window.Phantom;
  const bootNode = document.getElementById("settings-bootstrap");
  if (!bootNode) return;
  const boot = JSON.parse(bootNode.textContent);
  const config = boot.config;
  const presets = new Map((config.presets || []).map((preset) => [preset.id, preset]));
  const provider = document.getElementById("provider");
  const baseUrl = document.getElementById("base-url");
  const model = document.getElementById("model");
  const apiKey = document.getElementById("api-key");
  const temperature = document.getElementById("temperature");
  const maxTokens = document.getElementById("max-tokens");
  const note = document.getElementById("provider-note");
  const status = document.getElementById("llm-status");
  const stateTag = document.getElementById("llm-state");

  const setStatus = (message, type = "") => {
    status.textContent = message;
    status.className = `form-status ${type ? `is-${type}` : ""}`;
  };

  const syncPreset = () => {
    const preset = presets.get(provider.value);
    if (!preset) return;
    note.textContent = preset.note || "";
    if (!baseUrl.dataset.touched) baseUrl.value = preset.base_url || "";
    if (!model.dataset.touched) model.value = preset.model || "";
  };

  baseUrl.addEventListener("input", () => { baseUrl.dataset.touched = "1"; });
  model.addEventListener("input", () => { model.dataset.touched = "1"; });
  provider.addEventListener("change", syncPreset);
  syncPreset();

  document.getElementById("llm-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    setStatus("保存中…");
    try {
      const result = await Phantom.api("/api/settings/llm", {
        method: "PUT",
        body: JSON.stringify({
          provider: provider.value,
          base_url: baseUrl.value,
          model: model.value,
          api_key: apiKey.value,
          temperature: Number(temperature.value),
          max_tokens: Number(maxTokens.value),
        }),
      });
      apiKey.value = "";
      stateTag.textContent = result.configured ? "已配置" : "离线模式";
      stateTag.className = `tag ${result.configured ? "tag--green" : "tag--amber"}`;
      setStatus("配置已保存", "ok");
      Phantom.toast("模型配置已保存");
    } catch (error) {
      setStatus(error.message, "error");
    }
  });

  document.getElementById("test-llm").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    Phantom.setBusy(button, true, "测试中…");
    setStatus("正在请求模型…");
    try {
      const result = await Phantom.api("/api/settings/llm/test", { method: "POST" });
      setStatus(result.ok ? `${result.message}（${result.latency_ms} ms）` : result.message, result.ok ? "ok" : "error");
      Phantom.toast(result.ok ? "连接成功" : result.message, result.ok ? "info" : "error");
    } catch (error) {
      setStatus(error.message, "error");
    } finally {
      Phantom.setBusy(button, false);
    }
  });

  Phantom.api("/api/stats")
    .then((stats) => {
      document.getElementById("agentscope-version").textContent = stats.agentscope || "未安装";
    })
    .catch(() => {
      document.getElementById("agentscope-version").textContent = "检测失败";
    });
})();
