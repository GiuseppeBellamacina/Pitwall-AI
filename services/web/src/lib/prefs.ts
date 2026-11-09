// Preferences kept in the browser. localStorage can throw (private mode): they are optional.
export const saved = (k: string, d: string) => {
  try {
    return localStorage.getItem(k) ?? d;
  } catch {
    return d;
  }
};

export const save = (k: string, v: string) => {
  try {
    localStorage.setItem(k, v);
  } catch {}
};
