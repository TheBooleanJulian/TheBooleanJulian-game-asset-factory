// Read-only dashboard. All data is inserted as text or as attributes, never as HTML.
"use strict";

const STATE_CLASS = {
  awaiting_approval: "hold",
  approved: "good",
  published: "good",
  failed: "bad",
  revision_required: "bad",
  cancelled: "bad",
};

function el(tag, props, children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (key === "text") node.textContent = value;
    else if (key === "class") node.className = value;
    else node.setAttribute(key, value);
  }
  for (const child of children || []) node.append(child);
  return node;
}

async function getJson(path) {
  const response = await fetch(path, { headers: { Accept: "application/json" } });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`${path} returned ${response.status}`);
  return response.json();
}

function badge(state) {
  return el("span", { class: `badge ${STATE_CLASS[state] || ""}`.trim(), text: state.replaceAll("_", " ") });
}

async function loadAssets() {
  const list = document.getElementById("assets");
  const assets = await getJson("/api/assets");
  if (!assets.length) {
    list.replaceChildren(el("li", { class: "muted", text: "No assets yet. Register a specification with the command line." }));
    return;
  }
  list.replaceChildren(
    ...assets.map((asset) => {
      const item = el("li", { class: "asset", tabindex: "0", role: "button", "data-id": asset.asset_id }, [
        el("span", { class: "name", text: asset.name }),
        badge(asset.status),
        el("span", { class: "meta", text: `${asset.category} · ${asset.project || "no project"} · v${asset.latest_version ?? "-"}` }),
      ]);
      item.addEventListener("click", () => selectAsset(asset.asset_id, item));
      item.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          selectAsset(asset.asset_id, item);
        }
      });
      return item;
    })
  );
}

async function selectAsset(assetId, item) {
  for (const other of document.querySelectorAll(".asset")) other.setAttribute("aria-selected", "false");
  item.setAttribute("aria-selected", "true");
  const detail = document.getElementById("detail");
  detail.replaceChildren(el("h2", { id: "detail-title", text: "Details" }), el("p", { class: "muted", text: "Loading…" }));

  const [asset, job, files] = await Promise.all([
    getJson(`/api/assets/${encodeURIComponent(assetId)}`),
    getJson(`/api/assets/${encodeURIComponent(assetId)}/job`),
    getJson(`/api/assets/${encodeURIComponent(assetId)}/files`),
  ]);
  detail.replaceChildren(
    el("h2", { id: "detail-title", text: "Details" }),
    renderSummary(asset),
    renderJob(job),
    renderVersions(files)
  );
}

function renderSummary(asset) {
  const rows = [
    ["Asset", asset.asset_id],
    ["Status", asset.status.replaceAll("_", " ")],
    ["Project", asset.project || "none"],
    ["Pipeline", `${asset.production.pipeline} (${asset.production.priority}, ${asset.production.autonomy})`],
  ];
  return el("div", {}, [
    el("h3", { class: "name", text: asset.name }),
    ...rows.map(([label, value]) =>
      el("p", { class: "meta" }, [el("strong", { text: `${label}: ` }), el("span", { class: "mono", text: value })])
    ),
  ]);
}

function renderJob(job) {
  if (!job) {
    return el("div", {}, [
      el("h2", { text: "Job" }),
      el("p", { class: "muted", text: "No job yet. Run: job run <asset_id>" }),
    ]);
  }
  return el("div", {}, [
    el("h2", { text: `Job, version ${job.version}` }),
    el("p", {}, [badge(job.state)]),
    ...job.stages.map((stage) =>
      el("div", { class: "stage" }, [
        el("span", { class: "mono", text: stage.name }),
        el("span", { class: "meta", text: `${stage.status}, attempt ${stage.attempt}` }),
        stage.error ? el("span", { class: "meta", text: stage.error }) : el("span"),
      ])
    ),
  ]);
}

function renderVersions(files) {
  const sections = files.versions.map((version) =>
    el("div", { style: "margin-top:16px" }, [
      el("h2", { text: `Version ${version.version} files` }),
      el(
        "div",
        { class: "grid-files" },
        version.files.map((file) => {
          if (file.previewable) {
            return el("figure", {}, [
              el("img", { src: file.url, alt: file.path, loading: "lazy" }),
              el("figcaption", { text: file.kind }),
            ]);
          }
          return el("figure", {}, [
            el("a", { href: file.url, text: file.kind }),
            el("figcaption", { text: `${file.path} (${file.size_bytes} bytes)` }),
          ]);
        })
      ),
    ])
  );
  return el("div", {}, sections);
}

loadAssets().catch((error) => {
  document.getElementById("assets").replaceChildren(el("li", { class: "bad", text: `Could not load assets: ${error.message}` }));
});
