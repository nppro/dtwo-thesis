import * as THREE from "three";
import type {
  WarehouseLayout,
  AisleSegmentCongestion,
  RackDescriptor,
} from "../../../types/warehouse";
import {
  buildDatasetToDrawingX,
  convertApiToWorld,
  getWarehouseBounds,
  SCALE_FACTOR,
  DRAWING_RACK_FULL_WIDTH,
  getZoneVisualCenterX,
  type DatasetXMapper,
  WarehouseBounds,
} from "./SceneCoordinates";
import { stagingScatter } from "./PickerRouteLayer";

const HEAT_COLORS = {
  low:    new THREE.Color(0x22d3a0),
  medium: new THREE.Color(0xfbbf24),
  high:   new THREE.Color(0xef4444),
};

// Temperature-style readability: every active aisle shows a visible tint,
// not just the hot ones (low was 0.06 — effectively invisible).
const HEAT_OPACITY = { low: 0.3, medium: 0.5, high: 0.7 };

/** Fallback aisle gap (cm) when rack pair topology is unavailable. */
const DEFAULT_AISLE_GAP_CM = 58;

/** Dataset gap (cm) between adjacent column groups within one row — heat
 *  strips extend by half of this on each side so a row's segments tile the
 *  aisle continuously instead of leaving slivers between columns. */
const GROUP_GAP_CM = 18;

/** Margin (cm) so adjacent aisle strips never touch the rack faces. */
const AISLE_MARGIN_CM = 8;

interface AisleSlot {
  centerY: number; // dataset cm — middle of the walkable gap
  depth:   number; // dataset cm — gap size between facing rack rows
}

interface PickerDot {
  mesh: THREE.Mesh;
  segmentLabel: string;
  occupancy: number;
  blockingProb: number;
}

export class HeatmapLayer {
  private group:    THREE.Group;
  private planes:   Map<string, THREE.Mesh> = new Map(); // segment_label → plane
  private dotPool:  PickerDot[] = [];
  private bounds:   WarehouseBounds;
  private mapX:     DatasetXMapper;
  // "block|rowY" → walkable aisle gap adjacent to that storage row
  private aisleByRow: Map<string, AisleSlot> = new Map();
  private stagingRectCm = { xMin: 1361, xMax: 2241, yMin: 0, yMax: 540 };

  constructor(scene: THREE.Object3D, layout: WarehouseLayout) {
    this.group  = new THREE.Group();
    this.group.name = "heatmap";
    this.bounds = getWarehouseBounds();
    // Aisle-segment coordinates are raw dataset cm — map onto the drawing
    // layout used by RackLayer so heat planes sit under the visible racks.
    this.mapX   = buildDatasetToDrawingX(layout.zones, layout.racks);
    this.buildAisleLookup(layout.racks);

    // Staging rect — derived from zone data (right_lower + staging zones),
    // matching the same formula used in PickerRouteLayer for idle scatter.
    const rightLower = layout.zones.find(z => z.zone_key === "right_lower");
    const staging    = layout.zones.find(z => z.zone_key === "staging");
    if (rightLower) {
      const xCentre = getZoneVisualCenterX(rightLower);
      this.stagingRectCm = {
        xMin: xCentre - DRAWING_RACK_FULL_WIDTH / 2,
        xMax: xCentre + DRAWING_RACK_FULL_WIDTH / 2,
        yMin: staging?.y_min_cm ?? 0,
        yMax: staging?.y_max_cm ?? 540,
      };
    }

    // Pre-allocate 60 picker dot spheres
    const dotGeo = new THREE.SphereGeometry(10 * SCALE_FACTOR, 8, 8);
    for (let i = 0; i < 60; i++) {
      const m = new THREE.Mesh(
        dotGeo,
        new THREE.MeshPhongMaterial({
          color:            0x22d3a0,
          emissive:         new THREE.Color(0x22d3a0),
          emissiveIntensity: 0.5,
        }),
      );
      m.visible  = false;
      m.name     = "picker_dot";
      this.dotPool.push({ mesh: m, segmentLabel: "", occupancy: 0, blockingProb: 0 });
      this.group.add(m);
    }

    scene.add(this.group);
    this.showStagingIdle();
  }

  /**
   * Storage rows sit back-to-back in pairs; pickers walk the gaps BETWEEN
   * pairs (≈58 cm). A heat strip drawn at the storage row's own y hides
   * underneath the rack — instead it must fill the adjacent walkable gap:
   * front face (y_front) → gap below, back face (y_back) → gap above.
   * Gap sizes are measured from the actual neighbouring pair, so wider
   * cross-aisles (e.g. the 116 cm zone boundary) are covered fully.
   */
  private buildAisleLookup(racks: readonly RackDescriptor[]): void {
    for (const block of ["left", "right"] as const) {
      const rs = racks
        .filter((r) => r.block === block)
        .sort((a, b) => a.y_front_cm - b.y_front_cm);

      rs.forEach((r, i) => {
        const prevBack  = i > 0 ? rs[i - 1].y_back_cm : r.y_front_cm - DEFAULT_AISLE_GAP_CM;
        const nextFront = i < rs.length - 1 ? rs[i + 1].y_front_cm : r.y_back_cm + DEFAULT_AISLE_GAP_CM;
        const gapBelow  = Math.max(r.y_front_cm - prevBack, 30);
        const gapAbove  = Math.max(nextFront - r.y_back_cm, 30);

        this.aisleByRow.set(`${block}|${Math.round(r.y_front_cm)}`, {
          centerY: r.y_front_cm - gapBelow / 2,
          depth:   gapBelow,
        });
        this.aisleByRow.set(`${block}|${Math.round(r.y_back_cm)}`, {
          centerY: r.y_back_cm + gapAbove / 2,
          depth:   gapAbove,
        });
      });
    }
  }

  /** Walkable aisle gap serving a segment's storage row (block from x). */
  private aisleForSegment(seg: AisleSegmentCongestion): AisleSlot | undefined {
    const rowY  = Math.round((seg.y_start_cm + seg.y_end_cm) / 2);
    const block = (seg.x_start_cm + seg.x_end_cm) / 2 > 385 ? "right" : "left";
    return this.aisleByRow.get(`${block}|${rowY}`);
  }

  // ── Lazy plane creation from segment coordinates ──────────────────────────
  private getOrCreatePlane(seg: AisleSegmentCongestion): THREE.Mesh {
    const existing = this.planes.get(seg.segment_label);
    if (existing) return existing;

    // Map dataset x endpoints into drawing space, extended by half the
    // inter-column gap so a row's segments tile the aisle continuously
    // (columns at 86–118, 136–168, … become 77–127, 127–177, …).
    const x0   = Math.min(seg.x_start_cm, seg.x_end_cm) - GROUP_GAP_CM / 2;
    const x1   = Math.max(seg.x_start_cm, seg.x_end_cm) + GROUP_GAP_CM / 2;
    const xs   = this.mapX(x0);
    const xe   = this.mapX(x1);
    const midX = (xs + xe) / 2;
    const lenX = Math.abs(xe - xs);

    // Position the strip in the walkable gap next to this storage row —
    // NOT at the row's own y, which is underneath the rack and invisible.
    const aisle = this.aisleForSegment(seg);
    const midY  = aisle?.centerY ?? (seg.y_start_cm + seg.y_end_cm) / 2;
    const depth = Math.max((aisle?.depth ?? DEFAULT_AISLE_GAP_CM) - AISLE_MARGIN_CM, 24);

    const planeW = Math.max(lenX, 32) * SCALE_FACTOR;
    const planeD = depth * SCALE_FACTOR;

    const plane = new THREE.Mesh(
      new THREE.PlaneGeometry(planeW, planeD),
      new THREE.MeshLambertMaterial({
        transparent: true,
        opacity:     0,
        color:       HEAT_COLORS.low,
        depthWrite:  false,
        side:        THREE.DoubleSide,
      }),
    );
    plane.rotation.x = -Math.PI / 2;

    const pos = convertApiToWorld(midX, midY, this.bounds);
    plane.position.set(pos.x, 2 * SCALE_FACTOR, pos.z);
    plane.visible = false;

    this.planes.set(seg.segment_label, plane);
    this.group.add(plane);
    return plane;
  }

  showStagingIdle(count = 22): void {
    this.planes.forEach(p => { p.visible = false; });

    const { xMin, xMax, yMin, yMax } = this.stagingRectCm;
    const margin = 20;
    this.dotPool.forEach((d, i) => {
      if (i >= count) { d.mesh.visible = false; return; }
      const rawX = xMin + margin + stagingScatter(i + 1)   * (xMax - xMin - 2 * margin);
      const rawY = yMin + margin + stagingScatter(i + 101) * (yMax - yMin - 2 * margin);
      const pos  = convertApiToWorld(rawX, rawY, this.bounds);
      d.mesh.visible = true;
      d.mesh.position.set(pos.x, 40 * SCALE_FACTOR, pos.z);
      d.segmentLabel = "STAGING";
      d.occupancy    = count;
      d.blockingProb = 0;
      const mat = d.mesh.material as THREE.MeshPhongMaterial;
      mat.color.setHex(0x22d3a0);
      mat.emissive.setHex(0x22d3a0);
    });
  }

  update(segments: AisleSegmentCongestion[], _t: number): void {
    if (segments.length === 0) { this.showStagingIdle(); return; }

    // Reset dots
    this.dotPool.forEach(d => { d.mesh.visible = false; });
    let dotIdx = 0;

    // Hide all known planes; we'll re-show only active ones below
    this.planes.forEach(p => { p.visible = false; });

    for (const seg of segments) {
      // Segments without coordinates (e.g. aggregate responses for labels we
      // never saw live) cannot be positioned — creating a plane would drop a
      // junk marker at the origin. Skip unless the plane already exists.
      const hasCoords =
        seg.x_start_cm !== 0 || seg.x_end_cm !== 0 ||
        seg.y_start_cm !== 0 || seg.y_end_cm !== 0;
      if (!hasCoords && !this.planes.has(seg.segment_label)) continue;

      const plane = this.getOrCreatePlane(seg);
      const mat   = plane.material as THREE.MeshLambertMaterial;

      // Show plane for every segment — low at near-invisible opacity so all
      // aisles are always marked; medium/high at full opacity
      plane.visible  = true;
      mat.color.copy(HEAT_COLORS[seg.heat_level]);
      mat.opacity    = HEAT_OPACITY[seg.heat_level];

      // Picker dots at random jitter within segment bounds (skip if the
      // segment has no usable coordinates)
      if (!hasCoords) continue;
      for (let i = 0; i < seg.occupancy && dotIdx < this.dotPool.length; i++, dotIdx++) {
        const dot  = this.dotPool[dotIdx];
        dot.mesh.visible   = true;
        dot.segmentLabel   = seg.segment_label;
        dot.occupancy      = seg.occupancy;
        dot.blockingProb   = seg.blocking_probability;

        const xs    = this.mapX(seg.x_start_cm);
        const xe    = this.mapX(seg.x_end_cm);
        const rawX  = xs + Math.random() * (xe - xs);
        // Dots stand in the walkable aisle gap, like the heat strip
        const aisle = this.aisleForSegment(seg);
        const rawZ  = (aisle?.centerY ?? seg.y_start_cm) + (Math.random() - 0.5) * 16;
        const dotPos = convertApiToWorld(rawX, rawZ, this.bounds);
        dot.mesh.position.set(dotPos.x, 40 * SCALE_FACTOR, dotPos.z);

        const col = seg.was_blocked
          ? 0xf87171
          : seg.blocking_probability > 0.5 ? 0xfbbf24 : 0x22d3a0;
        const dmat = dot.mesh.material as THREE.MeshPhongMaterial;
        dmat.color.setHex(col);
        dmat.emissive.setHex(col);
      }
    }
  }

  tick(t: number): void {
    this.dotPool.forEach((d, i) => {
      if (d.mesh.visible)
        d.mesh.position.y = 40 * SCALE_FACTOR + Math.sin(t * 2 + i) * (8 * SCALE_FACTOR);
    });
    this.planes.forEach(p => {
      if (p.visible) {
        const mat = p.material as THREE.MeshLambertMaterial;
        if (mat.opacity > 0.4)
          mat.opacity = HEAT_OPACITY.high + Math.sin(t * 1.5) * 0.05;
      }
    });
  }

  raycastPicker(ray: THREE.Raycaster): { segmentLabel: string; occupancy: number; blockingProb: number } | null {
    const hits = ray.intersectObjects(this.dotPool.map(d => d.mesh));
    if (!hits.length) return null;
    const dot = this.dotPool.find(d => d.mesh === hits[0].object);
    return dot ? { segmentLabel: dot.segmentLabel, occupancy: dot.occupancy, blockingProb: dot.blockingProb } : null;
  }

  setVisible(v: boolean): void { this.group.visible = v; }
}
