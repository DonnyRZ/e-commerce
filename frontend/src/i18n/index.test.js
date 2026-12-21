import { getLocalePreference, SUPPORTED_LOCALES } from "./index";

describe("locale preference precedence", () => {
  beforeEach(() => window.localStorage.clear());

  test("offers only Indonesian and English and ignores retired preferences", () => {
    expect(SUPPORTED_LOCALES).toEqual(["id", "en"]);
    window.localStorage.setItem("mc_locale", "uz");
    expect(getLocalePreference("ru")).toBeNull();
  });

  test("keeps an explicitly selected store locale ahead of the account locale", () => {
    window.localStorage.setItem("mc_locale", "id");

    expect(getLocalePreference("en")).toBe("id");
  });

  test("uses the account locale when the browser has no saved selection", () => {
    expect(getLocalePreference("en")).toBe("en");
  });

  test("ignores an unsupported browser locale and uses a supported account locale", () => {
    window.localStorage.setItem("mc_locale", "ru");

    expect(getLocalePreference("en")).toBe("en");
  });
});
