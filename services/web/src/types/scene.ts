// Circuit scene produced by the `geo` service.

type Corner = { number: number; x: number; y: number; angle: number; name?: string };

/** Circuit scene produced by the `geo` service. */
export type Scene = {
  circuit: {
    name: string;
    key: number;
    rotation: number;
    outline: number[][];
    corners: Corner[];
    pitLoss: { normal: number; sc: number; vsc: number };
    lapMeters: number;
    raceLaps: number;
  };
  geo?: {
    lat: number;
    lon: number;
    scale: number; // meters per F1 unit
    east: number[];
    north: number[]; // geographic directions in F1 coordinates
    terrain: { minX: number; minY: number; maxX: number; maxY: number; cols: number; rows: number; heights: number[]; uvs: number[] };
    elev: number; // terrain height exaggeration, shared with the server-built geometry
    satellite?: string;
    satelliteLow?: string; // versioned texture URLs (full / 2048 px)
    buildingsUrl: string; // GLB with all buildings, extruded on the server
    trees: number[][]; // [x, y, scale, hue, lightness], sampled on the server
    water: number[][][];
    attribution: string;
  };
};

/** `building` = geo still working (503), `unavailable` = no geodata for the circuit. */
export type SceneStatus = "loading" | "building" | "ready" | "unavailable";
