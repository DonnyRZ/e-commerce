export const PRODUCT_SECTION_KEYS = ["best_sellers", "new_arrivals", "skincare", "daily_style"];
export const HOME_SECTION_KEYS = ["categories", ...PRODUCT_SECTION_KEYS];
const ALIASES = {
  departments: "categories",
  curated_primary: "new_arrivals",
  curated_secondary: "best_sellers",
};

export function canonicalSectionKey(key) {
  return ALIASES[key] || key;
}

// The editor, preview and storefront must resolve equal priorities the same way.
export function compareSections(a, b) {
  return (a.sort_order ?? 0) - (b.sort_order ?? 0) ||
    HOME_SECTION_KEYS.indexOf(a.key) - HOME_SECTION_KEYS.indexOf(b.key);
}

export function homepageSections(bundle, preview) {
  const hidden = new Set((bundle?.hidden_sections || []).map(canonicalSectionKey));
  const sections = new Map();
  for (const item of bundle?.sections || []) {
    const key = canonicalSectionKey(item.key);
    if (!HOME_SECTION_KEYS.includes(key) || (preview && item.id === preview.id)) continue;
    if (item.key === key || !sections.has(key)) {
      sections.set(key, { ...item, key, sourceKey: item.key });
    }
  }
  if (preview) {
    const key = canonicalSectionKey(preview.slug);
    if (preview.is_visible === false) hidden.add(key);
    else if (HOME_SECTION_KEYS.includes(key)) {
      hidden.delete(key);
      sections.set(key, { ...preview, key, sourceKey: preview.slug });
    }
  }
  // Departments are catalog-driven until the CMS overrides them.
  if (!sections.has("categories")) sections.set("categories", { key: "categories" });
  return [...sections.values()].filter(({ key }) => !hidden.has(key)).sort(compareSections);
}
