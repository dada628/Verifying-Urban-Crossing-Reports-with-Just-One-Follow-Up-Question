"use client";

import { useEffect, useRef } from "react";
import type { Map as LeafletMap } from "leaflet";
import { actionRules } from "../src/types/contracts";

export default function CoordinateMap({ lat, lon }: { lat: number; lon: number }) {
  const container = useRef<HTMLDivElement>(null);
  const instance = useRef<LeafletMap | null>(null);

  useEffect(() => {
    let cancelled = false;
    const node = container.current!;
    void import("leaflet").then((L) => {
      if (cancelled) return;
      const map = L.map(node, {
        center: [lat, lon], zoom: 18, maxZoom: 22, minZoom: 16,
        // Switching cases unmounts the entire map, including the permanent tooltip.
        zoomAnimation: false, markerZoomAnimation: false, fadeAnimation: false,
        scrollWheelZoom: false, attributionControl: false,
      });
      instance.current = map;
      L.circle([lat, lon], {
        radius: actionRules.actions[1].max_m, color: "#168876", weight: 2, dashArray: "5 5", fillOpacity: 0.09,
      }).addTo(map);
      L.circle([lat, lon], {
        radius: actionRules.actions[0].max_m, color: "#087b68", weight: 2, fillOpacity: 0.18,
      }).addTo(map);
      L.circleMarker([lat, lon], {
        radius: 8, color: "#fff", weight: 3, fillColor: "#086858", fillOpacity: 1,
      }).addTo(map).bindTooltip("报错点", { permanent: true, direction: "top", offset: [0, -12] });
      L.control.scale({ imperial: false }).addTo(map);
    });
    return () => {
      cancelled = true;
      instance.current?.remove();
      instance.current = null;
    };
  }, [lat, lon]);

  return (
    <div className="map-frame">
      <div ref={container} className="coordinate-map" aria-label="离线坐标示意图" />
      <button className="recenter" onClick={() => instance.current?.setView([lat, lon], 18, {animate:false})}>
        回到报错点
      </button>
    </div>
  );
}
