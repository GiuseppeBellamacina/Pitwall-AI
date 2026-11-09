// Browser capability check.

/** true if the browser can create a WebGL context (otherwise the 3D view is not offered). */
export function hasWebGL() {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch {
    return false;
  }
}
