import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls";
import type {
  WarehouseLayout,
  LayerVisibility,
  AisleSegmentCongestion,
  RouteWaypoint,
} from "../../../types/warehouse";
import { RackLayer } from "./RackLayer";
import type { WarehouseCellApiData } from "./RackLayer";
import { CorridorLayer } from "./CorridorLayer";
import { ZoneLayer } from "./ZoneLayer";
import { AccessPointLayer } from "./AccessPointLayer";
import { HeatmapLayer } from "./HeatmapLayer";
import { PickerRouteLayer } from "./PickerRouteLayer";
import { NavLayer } from "./NavLayer";
import { CellLayer } from "./CellLayer";
import { WarehouseShellLayer } from "./WarehouseShellLayer";
import { warehouseApi } from "../../../services/modules/WarehouseApiService";
import {
  DRAWING_DEPTH_UNITS,
  DRAWING_WIDTH_UNITS,
  SCALE_FACTOR,
  getSceneOffset,
  getWarehouseBounds,
  toScenePosition,
  type WarehouseBounds,
} from "./SceneCoordinates";

export type OnCellSelectFn = (label: string, rackId: string) => void;
export type OnPickerSelectFn = (
  segmentLabel: string,
  occupancy: number,
  blockingProb: number,
) => void;
export type OnAccessPointClickFn = (
  waypointLabel: string,
  belowY: number,
  aboveY: number,
) => void;

interface SceneCallbacks {
  onCellSelect: OnCellSelectFn;
  onPickerSelect: OnPickerSelectFn;
  onAccessPointClick: OnAccessPointClickFn;
}

export class SceneManager {
  private renderer!: THREE.WebGLRenderer;
  private scene!: THREE.Scene;
  private sceneRoot!: THREE.Group;
  private camera!: THREE.PerspectiveCamera;
  private controls!: OrbitControls;
  private rafId: number | null = null;
  private bounds!: WarehouseBounds;
  private layout!: WarehouseLayout;

  // Layers
  // private corridorLayer!: CorridorLayer;
  // private zoneLayer!: ZoneLayer;
  private rackLayer!: RackLayer;
  private warehouseShellLayer!: WarehouseShellLayer;
  // private accessPointLayer!: AccessPointLayer;
  private heatmapLayer!: HeatmapLayer;
  private pickerRouteLayer!: PickerRouteLayer;
  private navLayer!: NavLayer;
  private cellLayer!: CellLayer;

  // Orbit state
  // y-up scene: warehouse x -> Three x, warehouse y -> Three z, warehouse z -> Three y.
  private spherical = { r: 30, theta: Math.PI * 0.25, phi: Math.PI * 0.35 };
  private autoRotate = false;
  private centre = new THREE.Vector3(0, 0, 0);

  // Cleanup refs
  private resizeObserver: ResizeObserver | null = null;
  private eventTarget: HTMLCanvasElement | null = null;
  private onMouseMove: ((e: MouseEvent) => void) | null = null;
  private onClick: ((e: MouseEvent) => void) | null = null;
  private onKeyDown: ((e: KeyboardEvent) => void) | null = null;

  // Active scenario index (0–17). Controls which of the 18 simulation scenarios
  // is rendered in the 3D scene. Change via setScenarioIndex().
  private scenarioIndex: number = 0;

  init(
    container: HTMLDivElement,
    layout: WarehouseLayout,
    callbacks: SceneCallbacks,
    scenarioIndex: number = 0,
  ): void {
    this.scenarioIndex = scenarioIndex;
    this.layout = layout;
    // Renderer
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setSize(container.clientWidth, container.clientHeight);
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    container.appendChild(this.renderer.domElement);

    // Scene — white background so the layout reads clearly
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0xfafafa);
    this.scene.fog = new THREE.Fog(0xfafafa, 35, 80);
    this.bounds = getWarehouseBounds();
    this.sceneRoot = new THREE.Group();
    this.sceneRoot.name = "warehouse_centered_root";

    this.scene.add(this.sceneRoot);

    // Camera
    const { clientWidth, clientHeight } = container;
    this.camera = new THREE.PerspectiveCamera(
      45,
      clientWidth / clientHeight,
      0.05,
      120,
    );
    this.camera.up.set(0, 1, 0);
    this.updateCameraFromSpherical();
    this.initControls();

    // Lights — tuned for white background readability
    const ambient = new THREE.AmbientLight(0xffffff, 0.7);
    const dir = new THREE.DirectionalLight(0x334455, 1.2);
    dir.position.set(5, 12, 8);
    dir.castShadow = true;
    const fill = new THREE.DirectionalLight(0xffffff, 0.3);
    fill.position.set(-6, 5, 8);
    this.scene.add(ambient, dir, fill);

    // const axesHelper = new THREE.AxesHelper(5); // Tham số là độ dài của các trục (5 mét)
    // this.scene.add(axesHelper);

    // Build layers
    this.warehouseShellLayer = new WarehouseShellLayer(this.sceneRoot);
    // this.corridorLayer = new CorridorLayer(this.sceneRoot, layout);
    // this.zoneLayer = new ZoneLayer(this.sceneRoot, layout);
    this.rackLayer = new RackLayer(this.sceneRoot, layout);

    // this.accessPointLayer = new AccessPointLayer(
    //   this.sceneRoot,
    //   layout,
    //   callbacks.onAccessPointClick,
    // );
    this.heatmapLayer = new HeatmapLayer(this.sceneRoot, layout);
    this.pickerRouteLayer = new PickerRouteLayer(this.sceneRoot, layout);
    this.navLayer = new NavLayer(this.sceneRoot, layout);
    this.cellLayer = new CellLayer(this.sceneRoot, callbacks.onCellSelect);
    this.reloadInventory();

    // Suppress unused variable warning — corridorLayer / zoneLayer build the scene in their constructors
    void this.warehouseShellLayer;
    // void this.corridorLayer;
    // void this.zoneLayer;

    // Events
    this.bindEvents(
      container,
      callbacks.onPickerSelect,
      callbacks.onCellSelect,
    );

    // Animate
    this.animate();
  }

  private updateCameraFromSpherical(): void {
    const { r, theta, phi } = this.spherical;
    this.camera.position.set(
      this.centre.x + r * Math.sin(phi) * Math.sin(theta),
      this.centre.y + r * Math.cos(phi),
      this.centre.z + r * Math.sin(phi) * Math.cos(theta),
    );
    this.camera.lookAt(this.centre);
  }

  private initControls(): void {
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.target.copy(this.centre);
    this.controls.minDistance = 2;
    this.controls.maxDistance = 30;
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.addEventListener("change", () => this.clampControlsTarget());
    this.controls.update();
  }

  private clampControlsTarget(): void {
    if (!this.controls) return;
    // Giới hạn camera trong phạm vi nửa chiều rộng/sâu (âm sang dương)
    const halfW = (DRAWING_WIDTH_UNITS / 2) * SCALE_FACTOR;
    const halfD = (DRAWING_DEPTH_UNITS / 2) * SCALE_FACTOR;

    const old = this.controls.target.clone();
    this.controls.target.x = Math.max(
      -halfW,
      Math.min(halfW, this.controls.target.x),
    );
    this.controls.target.z = Math.max(
      -halfD,
      Math.min(halfD, this.controls.target.z),
    );
    this.controls.target.y = Math.max(
      0,
      Math.min(SCALE_FACTOR * 800, this.controls.target.y),
    );
    const delta = this.controls.target.clone().sub(old);
    this.camera.position.add(delta);
  }

  private animate = (): void => {
    this.rafId = requestAnimationFrame(this.animate);
    const t = performance.now() * 0.001;

    if (this.autoRotate) {
      this.controls.autoRotate = true;
      this.controls.autoRotateSpeed = 0.7;
    } else {
      this.controls.autoRotate = false;
    }

    this.controls.update();
    this.heatmapLayer.tick(t);
    this.cellLayer.tickLOD(this.camera);
    // this.accessPointLayer.tick(t);
    this.renderer.render(this.scene, this.camera);
  };

  // Public: update layer visibility from checkbox toggles
  setLayerVisibility(layers: LayerVisibility): void {
    this.heatmapLayer.setVisible(layers.heatmap);
    this.pickerRouteLayer.setVisible(layers.pickerRoutes);
    this.navLayer.setVisible(layers.navLayer);
    // this.accessPointLayer.setVisible(layers.accessPoints);
    // blockedZones and skuDensity are future extensions — wire when implemented
  }

  // ── Inventory / scenario helpers ────────────────────────────────────────────

  /**
   * Fetch exactly one scenario's worth of inventory (one SKU per physical cell)
   * and hand it to CellLayer for rendering. Safe to call any time — clears and
   * redraws the existing boxes on each call.
   */
  private reloadInventory(): void {
    warehouseApi
      .getInventorySnapshot("class_based", this.scenarioIndex)
      .then((snapshot) => {
        this.cellLayer.loadInventory(snapshot.items);
        return this.cellLayer.fillInventory(this.rackLayer.rackGroup);
      })
      .catch((err) => console.warn("[CellLayer] inventory load failed", err));
  }

  /**
   * Switch to a different simulation scenario (0–17) and re-render inventory.
   * Each scenario represents a different stock-assignment plan from the CSV.
   */
  setScenarioIndex(index: number): void {
    if (index < 0 || index > 17) return;
    this.scenarioIndex = index;
    this.reloadInventory();
  }

  // Public: push new congestion data
  updateCongestion(segments: AisleSegmentCongestion[], t: number): void {
    this.heatmapLayer.update(segments, t);
  }

  // Public: load per-operator route waypoints and render tube paths
  loadPickerRoutes(routes: RouteWaypoint[][]): void {
    this.pickerRouteLayer.loadRoutes(routes);
  }

  // Public: pre-wave idle — render picker dots in the staging area
  showStagingIdle(): void {
    this.heatmapLayer.showStagingIdle();
  }

  // Public: advance picker head positions to the given simulation time (replay mode)
  setReplayTime(simTimeS: number): void {
    this.pickerRouteLayer.setReplayTime(simTimeS);
  }

  populateWarehouse(
    apiData: WarehouseCellApiData[],
    layout: WarehouseLayout,
  ): void {
    this.rackLayer.populateWarehouse(apiData);
  }

  // Public: fly camera to a warehouse coordinate
  flyTo(x: number, y: number, zHeight: number): void {
    const start = this.camera.position.clone();
    const targetStart = this.controls.target.clone();
    const focus = toScenePosition(x, y, zHeight, this.bounds);
    const target = new THREE.Vector3(focus.x + 2, focus.y + 1.5, focus.z + 2);
    let frame = 0;
    const fly = (): void => {
      frame++;
      const alpha = Math.min(frame / 90, 1);
      const ease = alpha * alpha * (3 - 2 * alpha);
      this.camera.position.lerpVectors(start, target, ease);
      this.controls.target.lerpVectors(targetStart, focus, ease);
      this.controls.update();
      if (alpha < 1) requestAnimationFrame(fly);
    };
    requestAnimationFrame(fly);
  }

  // Public: search + highlight a storage location
  async highlightCell(
    label: string,
    rackId: string,
    x: number,
    y: number,
    zHeight: number,
  ): Promise<void> {
    await this.cellLayer.materialise(rackId, this.layout);
    this.cellLayer.highlight(label);
    this.flyTo(x, y, zHeight);
  }

  // Public: keyboard shortcuts
  setView(preset: "perspective" | "top" | "isometric"): void {
    if (preset === "top") {
      this.camera.up.set(0, 0, 1);
      this.camera.position.set(
        this.centre.x,
        this.centre.y + 26,
        this.centre.z,
      );
      this.controls.target.copy(this.centre);
      this.controls.update();
      return;
    }

    this.camera.up.set(0, 1, 0);
    if (preset === "perspective")
      this.spherical = { r: 18, theta: Math.PI * 0.28, phi: Math.PI * 0.35 };
    if (preset === "isometric")
      this.spherical = { r: 14, theta: Math.PI * 0.55, phi: Math.PI * 0.3 };
    this.updateCameraFromSpherical();
    this.controls.target.copy(this.centre);
    this.controls.update();
  }

  toggleAutoRotate(): void {
    this.autoRotate = !this.autoRotate;
  }
  toggleNavLayer(): void {
    this.navLayer.toggle();
  }

  // Resize handler
  resize(w: number, h: number): void {
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
  }

  // Cleanup
  destroy(): void {
    if (this.rafId !== null) cancelAnimationFrame(this.rafId);
    this.resizeObserver?.disconnect();
    this.unbindEvents();
    this.controls?.dispose();
    this.cellLayer?.dispose();
    this.rackLayer?.dispose();
    this.pickerRouteLayer?.dispose();
    this.disposeScene();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }

  // --- PRIVATE: orbit + raycaster events ---
  private bindEvents(
    container: HTMLDivElement,
    onPickerSelect: OnPickerSelectFn,
    onCellSelect: OnCellSelectFn,
  ): void {
    const el = this.renderer.domElement;
    this.eventTarget = el;

    this.onMouseMove = (e: MouseEvent) => {
      const rect = el.getBoundingClientRect();
      const mouse = new THREE.Vector2(
        ((e.clientX - rect.left) / rect.width) * 2 - 1,
        -((e.clientY - rect.top) / rect.height) * 2 + 1,
      );
      const ray = new THREE.Raycaster();
      ray.setFromCamera(mouse, this.camera);
      const rackHit = this.rackLayer.raycast(ray);
      this.rackLayer.setHoveredZone(rackHit?.zoneKey ?? null);
      el.title = rackHit
        ? `${rackHit.zoneKey}: ${rackHit.rack.front_label}/${rackHit.rack.back_label} (${rackHit.rackId})`
        : "";
    };

    this.onClick = (e: MouseEvent) => {
      if (Math.abs(e.movementX) + Math.abs(e.movementY) > 4) return; // was a drag
      const rect = el.getBoundingClientRect();
      const mouse = new THREE.Vector2(
        ((e.clientX - rect.left) / rect.width) * 2 - 1,
        -((e.clientY - rect.top) / rect.height) * 2 + 1,
      );
      const ray = new THREE.Raycaster();
      ray.setFromCamera(mouse, this.camera);

      // Priority 1: storage cells
      const cellHit = this.cellLayer.raycast(ray);
      if (cellHit) {
        onCellSelect(cellHit.label, cellHit.rackId);
        return;
      }

      // Priority 2: access point spheres
      // const apHit = this.accessPointLayer.raycast(ray);
      // if (apHit) return; // handled inside AccessPointLayer (fires callback)

      // Priority 3: invisible rack hit boxes
      const rackHit = this.rackLayer.raycast(ray);
      if (rackHit) {
        onCellSelect(rackHit.label, rackHit.rackId);
        return;
      }

      // Priority 4: picker dots in heatmap
      const pickerHit = this.heatmapLayer.raycastPicker(ray);
      if (pickerHit) {
        onPickerSelect(
          pickerHit.segmentLabel,
          pickerHit.occupancy,
          pickerHit.blockingProb,
        );
      }
    };

    this.onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "r" || e.key === "R") this.toggleAutoRotate();
      if (e.key === "t" || e.key === "T") this.setView("top");
      if (e.key === "p" || e.key === "P") this.setView("perspective");
      if (e.key === "i" || e.key === "I") this.setView("isometric");
      if (e.key === "n" || e.key === "N") this.toggleNavLayer();
    };

    window.addEventListener("mousemove", this.onMouseMove);
    el.addEventListener("click", this.onClick);
    window.addEventListener("keydown", this.onKeyDown);

    this.resizeObserver = new ResizeObserver(() => {
      this.resize(container.clientWidth, container.clientHeight);
    });
    this.resizeObserver.observe(container);
  }

  private unbindEvents(): void {
    const el = this.eventTarget;
    if (this.onMouseMove)
      window.removeEventListener("mousemove", this.onMouseMove);
    if (el && this.onClick) el.removeEventListener("click", this.onClick);
    if (this.onKeyDown) window.removeEventListener("keydown", this.onKeyDown);
    this.eventTarget = null;
    this.onMouseMove = null;
    this.onClick = null;
    this.onKeyDown = null;
  }

  private disposeScene(): void {
    this.scene.traverse((obj) => {
      const mesh = obj as THREE.Mesh;
      if (mesh.geometry) mesh.geometry.dispose();
      const material = mesh.material;
      if (Array.isArray(material)) material.forEach((m) => m.dispose());
      else if (material) material.dispose();
    });
    this.scene.clear();
  }
}
