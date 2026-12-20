/* ==============================================================================
  Module Name   : image_loader.js
  Author        : ADN
  Version       : 1.6.0
  Date          : December 11 2026
  Environment   : ComfyUI (Custom Nodes - BaseWidget setValue API)
  Dependencies  : /adn/list_images backend route, /view ComfyUI endpoint

  Description :
    ComfyUI frontend extension for ADN_Image_Loader_Node and ADN_Image_Loader_Batch_Node
    to dynamically filter the image_file dropdown based on the selected
    sub_folder, display inline node thumbnail previews (including live index
    scrubbing and active batch step tracking), and show a floating hover
    thumbnail when browsing filenames in the dropdown list.
   ============================================================================== */

import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

// Shared floating tooltip element for hover previews in the file dropdown
let hoverTooltip = null;
let hoverImg = null;
let hoverLabel = null;
let activeHoverContext = null;

/**
 * Lazily initializes and returns the floating DOM tooltip for file hover previews.
 */
function getHoverTooltip() {
    if (!hoverTooltip) {
        hoverTooltip = document.createElement("div");
        Object.assign(hoverTooltip.style, {
            position: "fixed",
            zIndex: "9999999",
            pointerEvents: "none",
            display: "none",
            backgroundColor: "rgba(25, 25, 28, 0.96)",
            border: "1px solid #666",
            borderRadius: "6px",
            padding: "6px",
            boxShadow: "0 6px 18px rgba(0, 0, 0, 0.7)",
            maxWidth: "240px",
            textAlign: "center",
        });

        hoverImg = document.createElement("img");
        Object.assign(hoverImg.style, {
            maxWidth: "220px",
            maxHeight: "220px",
            display: "block",
            borderRadius: "4px",
            objectFit: "contain",
            margin: "0 auto",
        });
        hoverImg.onerror = () => hideHoverPreview();

        hoverLabel = document.createElement("div");
        Object.assign(hoverLabel.style, {
            color: "#eee",
            fontSize: "11px",
            fontFamily: "sans-serif",
            marginTop: "5px",
            wordBreak: "break-all",
        });

        hoverTooltip.appendChild(hoverImg);
        hoverTooltip.appendChild(hoverLabel);
        document.body.appendChild(hoverTooltip);
    }
    return hoverTooltip;
}

/**
 * Hides the floating hover preview tooltip.
 */
function hideHoverPreview() {
    if (hoverTooltip) {
        hoverTooltip.style.display = "none";
    }
}

/**
 * Builds the ComfyUI /view URL for a given file, subfolder, and root type.
 */
function buildViewUrl(filename, subfolder, rootType) {
    const params = new URLSearchParams({
        filename: filename,
        type: rootType || "input",
        subfolder: subfolder || "",
    });
    return api.apiURL(`/view?${params.toString()}`);
}

/**
 * Renders an inline thumbnail preview directly onto a LiteGraph node.
 */
function renderNodePreview(node, filename, subfolder, rootType) {
    if (!filename || filename === "no_image.jpg") {
        node.imgs = null;
        node.setDirtyCanvas(true, true);
        return;
    }
    const img = new Image();
    img.onload = () => {
        node.imgs = [img];
        node.setDirtyCanvas(true, true);
    };
    img.onerror = () => {
        node.imgs = null;
        node.setDirtyCanvas(true, true);
    };
    img.src = buildViewUrl(filename, subfolder, rootType);
}

/**
 * Hooks into ComfyUI's official BaseWidget.setValue method and legacy callback
 * to react cleanly whenever a widget value changes without breaking Vue proxies.
 */
function watchWidgetValue(widget, onChange) {
    if (!widget || widget._adnWatched) return;
    widget._adnWatched = true;

    let lastValue = widget.value;
    const notifyIfChanged = (val) => {
        if (val !== lastValue) {
            lastValue = val;
            onChange(val);
        }
    };

    if (typeof widget.setValue === "function") {
        const origSetValue = widget.setValue;
        widget.setValue = function (value, options) {
            const res = origSetValue.apply(this, arguments);
            notifyIfChanged(this.value);
            return res;
        };
    }

    const origCallback = widget.callback;
    widget.callback = function (value) {
        if (origCallback) origCallback.apply(this, arguments);
        notifyIfChanged(this.value !== undefined ? this.value : value);
    };
}

/**
 * Resolves the folder context matching the hovered dropdown option.
 */
function resolveContextForFilename(filename) {
    if (activeHoverContext?.files?.includes(filename)) {
        return activeHoverContext;
    }
    // Fallback: check selected or existing ADN_Image_Loader_Node instances on the graph
    const nodes = app.graph?._nodes || [];
    const selectedLoader = nodes.find(
        (n) => n.comfyClass === "ADN_Image_Loader_Node" && n.is_selected && n._adnFolderState?.files?.includes(filename)
    );
    if (selectedLoader) {
        return selectedLoader._adnFolderState;
    }
    const anyLoader = nodes.find(
        (n) => n.comfyClass === "ADN_Image_Loader_Node" && n._adnFolderState?.files?.includes(filename)
    );
    return anyLoader ? anyLoader._adnFolderState : null;
}

// Global mousemove listener supporting LiteGraph (.litecontextmenu) and ComfyUI V2 / PrimeVue dropdowns
document.addEventListener("mousemove", (e) => {
    const target = e.target instanceof Element ? e.target : e.target?.parentElement;
    if (!target) {
        hideHoverPreview();
        return;
    }

    const menuEl = target.closest(
        ".litecontextmenu, .p-select-overlay, .p-listbox, .p-popover, [role='listbox']"
    );
    if (!menuEl) {
        hideHoverPreview();
        return;
    }

    const entryEl = target.closest(
        ".litemenu-entry, .p-select-option, .p-listbox-option, [role='option']"
    );
    if (!entryEl) {
        hideHoverPreview();
        return;
    }

    const filename = entryEl.textContent?.trim();
    if (!filename || filename === "no_image.jpg") {
        hideHoverPreview();
        return;
    }

    const ctx = resolveContextForFilename(filename);
    if (!ctx) {
        hideHoverPreview();
        return;
    }

    const tooltip = getHoverTooltip();
    const url = buildViewUrl(filename, ctx.subfolder, ctx.rootType);
    if (hoverImg.dataset.currentUrl !== url) {
        hoverImg.dataset.currentUrl = url;
        hoverImg.src = url;
        hoverLabel.textContent = filename;
    }

    const rect = menuEl.getBoundingClientRect();
    const tooltipWidth = 236;
    let left = rect.right + 10;
    if (left + tooltipWidth > window.innerWidth) {
        left = Math.max(10, rect.left - tooltipWidth - 10);
    }
    const top = Math.min(Math.max(10, e.clientY - 60), window.innerHeight - 260);

    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${top}px`;
    tooltip.style.display = "block";
}, true);

// Hide tooltip when clicking anywhere (without wiping activeHoverContext before menu opens)
document.addEventListener("mousedown", () => {
    hideHoverPreview();
}, true);

// Intercept server-side auto-queued batch prompts via WebSocket executing event
api.addEventListener("executing", ({ detail }) => {
    if (!detail) return;
    const node = app.graph?.getNodeById(Number(detail)) || app.graph?.getNodeById(String(detail));
    if (node && node.comfyClass === "ADN_Image_Loader_Batch_Node" && typeof node._adnSyncBatchExecution === "function") {
        node._adnSyncBatchExecution();
    }
});


// Register the ComfyUI frontend extension using the post-creation nodeCreated hook
app.registerExtension({

    name: "ADN.ImageLoaderDynamicPreview",
    
    nodeCreated(node) {

        // Helper to cleanly update a widget value via BaseWidget.setValue or fallback
        const setWidgetValueSafe = (widget, newValue) => {
            if (!widget) return;
            if (typeof widget.setValue === "function") {
                widget.setValue(newValue, { e: null, node, canvas: app.canvas });
            } else {
                widget.value = newValue;
            }
        };
    
        // =====================================================================
        // 1. SINGLE IMAGE LOADER NODE (ADN_Image_Loader_Node)
        // =====================================================================
        if (node.comfyClass === "ADN_Image_Loader_Node") {
            const folderWidget = node.widgets?.find((w) => w.name === "sub_folder");
            const fileWidget = node.widgets?.find((w) => w.name === "image_file");
            if (!folderWidget || !fileWidget) return;

            node._adnFolderState = {
                rootType: "input",
                subfolder: "",
                files: [],
            };

            const refreshSingleFolder = async (preserveCurrentSelection = false) => {
                const folderSpec = folderWidget.value || "input";
                try {
                    const resp = await api.fetchApi(
                        `/adn/list_images?folder=${encodeURIComponent(folderSpec)}`
                    );
                    if (!resp.ok) return;
                    const data = await resp.json();
                    const files = data.files && data.files.length > 0 ? data.files : ["no_image.jpg"];

                    node._adnFolderState = {
                        rootType: data.root_type || "input",
                        subfolder: data.subfolder || "",
                        files: files,
                    };
                    activeHoverContext = node._adnFolderState;

                    if (fileWidget.options) {
                        fileWidget.options.values = files;
                    }

                    const currentFile = fileWidget.value;
                    const nextFile = preserveCurrentSelection && files.includes(currentFile)
                        ? currentFile
                        : files[0];

                    setWidgetValueSafe(fileWidget, nextFile);
                    renderNodePreview(
                        node,
                        nextFile,
                        node._adnFolderState.subfolder,
                        node._adnFolderState.rootType
                    );
                } catch (err) {
                    console.error("[ADN] Failed to fetch subfolder images:", err);
                }
            };

            const origOnSelected = node.onSelected;
            node.onSelected = function () {
                if (origOnSelected) origOnSelected.apply(this, arguments);
                activeHoverContext = node._adnFolderState;
            };

            const origOnMouseDown = node.onMouseDown;
            node.onMouseDown = function () {
                activeHoverContext = node._adnFolderState;
                if (origOnMouseDown) return origOnMouseDown.apply(this, arguments);
            };

            watchWidgetValue(folderWidget, () => refreshSingleFolder(false));
            watchWidgetValue(fileWidget, (newFile) => {
                activeHoverContext = node._adnFolderState;
                renderNodePreview(
                    node,
                    newFile,
                    node._adnFolderState.subfolder,
                    node._adnFolderState.rootType
                );
            });

            setTimeout(() => refreshSingleFolder(true), 100);
        }
    
        // =====================================================================
        // 2. BATCH IMAGE LOADER NODE (ADN_Image_Loader_Batch_Node)
        // =====================================================================
        if (node.comfyClass === "ADN_Image_Loader_Batch_Node") {
            const folderWidget = node.widgets?.find((w) => w.name === "sub_folder");
            const batchModeWidget = node.widgets?.find((w) => w.name === "process_batch");
            const indexWidget = node.widgets?.find((w) => w.name === "image_start");
            const countWidget = node.widgets?.find((w) => w.name === "image_number");
            if (!folderWidget || !indexWidget) return;

            node._adnBatchState = {
                rootType: "input",
                subfolder: "",
                files: [],
                batchStep: -1, // 0-based internal step index
            };

            // Renders the image matching the 1-based user index (or clears preview if out of bounds)
            const updateBatchPreviewByIndex = (oneBasedIndex) => {
                const files = node._adnBatchState.files;
                const zeroIdx = Math.floor(Number(oneBasedIndex) || 1) - 1;
                if (!files || files.length === 0 || zeroIdx < 0 || zeroIdx >= files.length) {
                    renderNodePreview(node, null, "", "input");
                    return;
                }
                const filename = files[zeroIdx];
                renderNodePreview(
                    node,
                    filename,
                    node._adnBatchState.subfolder,
                    node._adnBatchState.rootType
                );
            };

            // Fetches the sorted file list for the selected sub_folder and updates preview
            const refreshBatchFolder = async (overrideOneBasedIndex = null) => {
                const folderSpec = folderWidget.value || "input";
                try {
                    const resp = await api.fetchApi(
                        `/adn/list_images?folder=${encodeURIComponent(folderSpec)}`
                    );
                    if (!resp.ok) {
                        console.error("[ADN] /adn/list_images returned HTTP", resp.status);
                        return;
                    }
                    const data = await resp.json();
                    node._adnBatchState.rootType = data.root_type || "input";
                    node._adnBatchState.subfolder = data.subfolder || "";
                    node._adnBatchState.files = data.files || [];

                    const idxToShow = overrideOneBasedIndex !== null ? overrideOneBasedIndex : indexWidget.value;
                    updateBatchPreviewByIndex(idxToShow);
                } catch (err) {
                    console.error("[ADN] Failed to fetch batch subfolder images:", err);
                }
            };

            // Called when ComfyUI executes this node (handles both TEST mode and auto-queued BATCH steps)
            node._adnSyncBatchExecution = async () => {
                const isBatch = Boolean(batchModeWidget?.value);
                if (!isBatch) {
                    node._adnBatchState.batchStep = -1;
                    await refreshBatchFolder(indexWidget.value);
                    return;
                }

                const startZeroIdx = Math.max(0, Math.floor(Number(indexWidget.value) || 1) - 1);
                const maxCount = countWidget ? Math.floor(Number(countWidget.value)) : -1;

                // Advance tracked 0-based batch step across auto-queued iterations
                if (node._adnBatchState.batchStep < 0) {
                    node._adnBatchState.batchStep = startZeroIdx;
                } else {
                    node._adnBatchState.batchStep += 1;
                }

                await refreshBatchFolder(node._adnBatchState.batchStep + 1);

                // Reset step counter once folder end or image_number limit is reached
                const total = node._adnBatchState.files.length;
                const endZeroIdx = maxCount < 0 ? total : Math.min(total, startZeroIdx + Math.max(0, maxCount));
                if (total > 0 && node._adnBatchState.batchStep >= endZeroIdx - 1) {
                    node._adnBatchState.batchStep = -1;
                }
            };

            // Watch sub_folder changes via BaseWidget.setValue and reset batch parameters
            watchWidgetValue(folderWidget, () => {
                node._adnBatchState.batchStep = -1;
                setWidgetValueSafe(indexWidget, 1);
                setWidgetValueSafe(countWidget, -1);
                setWidgetValueSafe(batchModeWidget, false);
                refreshBatchFolder(1);
                node.setDirtyCanvas(true, true);
            });

            // Watch manual image_start changes (1-based typing, arrows, or mouse drag)
            watchWidgetValue(indexWidget, (value) => {
                node._adnBatchState.batchStep = -1;
                if (node._adnBatchState.files.length > 0) {
                    updateBatchPreviewByIndex(value);
                } else {
                    refreshBatchFolder(value);
                }
            });

            // Reset tracked batch step when image_number changes
            if (countWidget) {
                watchWidgetValue(countWidget, () => {
                    node._adnBatchState.batchStep = -1;
                });
            }

            // Reset tracked batch step when switching between TEST and BATCH modes
            if (batchModeWidget) {
                watchWidgetValue(batchModeWidget, () => {
                    node._adnBatchState.batchStep = -1;
                    updateBatchPreviewByIndex(indexWidget.value);
                });
            }

            // Initial synchronization once node values are hydrated
            setTimeout(() => refreshBatchFolder(indexWidget.value), 100);
        }

    },
});
