const RAD = Math.PI / 180;

/**
 * Sun position using the simplified NOAA formula (error < 1°).
 * @param date instant (UTC)
 * @param lat latitude in degrees
 * @param lon longitude in degrees (east positive)
 * @returns azimuth (radians, clockwise from north) and elevation (radians, negative below the horizon)
 */
export function sunPosition(date: Date, lat: number, lon: number) {
  const d = date.getTime() / 86_400_000 - 10957.5; // days since J2000 (2000-01-01 12:00 UTC)
  const g = (357.529 + 0.98560028 * d) * RAD;      // mean anomaly
  const L = (280.459 + 0.98564736 * d + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * RAD; // ecliptic longitude
  const e = (23.439 - 0.00000036 * d) * RAD;       // obliquity
  const ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L));
  const dec = Math.asin(Math.sin(e) * Math.sin(L));
  const gmst = (18.697374558 + 24.06570982441908 * d) % 24;
  const ha = (gmst * 15 + lon) * RAD - ra;         // local hour angle
  const phi = lat * RAD;
  const elevation = Math.asin(Math.sin(phi) * Math.sin(dec) + Math.cos(phi) * Math.cos(dec) * Math.cos(ha));
  const az = Math.atan2(-Math.sin(ha), Math.tan(dec) * Math.cos(phi) - Math.sin(phi) * Math.cos(ha));
  return { azimuth: (az + 2 * Math.PI) % (2 * Math.PI), elevation };
}
