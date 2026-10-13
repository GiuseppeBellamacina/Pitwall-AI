import { expect, test } from "bun:test";
import { localStart, weatherText } from "./RaceScreens";

test("local start time from UTC and GMT offset", () => {
  expect(localStart({ session_key: 1, date_start: "2024-05-26T13:03:00+00:00", gmt_offset: "02:00:00" })).toContain("15:03");
  expect(localStart({ session_key: 1, date_start: "2024-06-09T18:00:00+00:00", gmt_offset: "-04:00:00" })).toContain("14:00");
});

test("weather summary", () => {
  expect(weatherText({ air_temperature: 21.4, track_temperature: 40, humidity: 60, wind_speed: 2, rainfall: 0 })).toBe(
    "aria 21°, pista 40°, umidità 60%, vento 7 km/h, asciutto",
  );
});
