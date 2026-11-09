import { ES } from "../config";

/** Lap history of a driver for a session, from Elasticsearch (daily indices). */
export async function history(driver: number, session: number | null) {
  const r = await fetch(`${ES}/f1-timing-*/_search`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      size: 100,
      sort: [{ lap_number: "asc" }],
      _source: ["lap_number", "lap_duration", "is_pit_out_lap"],
      collapse: { field: "lap_number" }, // the same race may be indexed more than once (playlist loop)
      query: { bool: { filter: [{ term: { type: "lap" } }, { term: { driver_number: driver } }, { term: { session_key: session } }] } },
    }),
  })
    .then((r) => r.json())
    .catch(() => null);
  return Response.json((r?.hits?.hits ?? []).map((h: any) => h._source));
}
