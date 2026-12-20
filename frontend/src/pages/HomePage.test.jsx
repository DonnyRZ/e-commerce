import { act } from "react";
import { createRoot } from "react-dom/client";
import { getProducts } from "@/lib/api";
import HomePage from "./HomePage";
import CmsPublicPage from "./CmsPublicPage";

let mockCatalog;
let mockCms;
let mockSelectedQuery;
let mockProducts;

jest.mock("@tanstack/react-query", () => ({
  useQuery: ({ queryKey, queryFn, enabled, select }) => {
    if (queryKey[1] === "home-selected" && enabled) mockSelectedQuery = queryFn;
    if (queryKey[0] === "catalog-tree") {
      return {
        data: mockCatalog || [{
          id: "dept-batik",
          slug: "batik",
          kind: "department",
          is_active: true,
          product_count: 0,
          children: [],
          image_url: null,
          translations: { id: { title: "Batik" } },
        }],
        isSuccess: true,
        isLoading: false,
        isError: false,
      };
    }
    if (queryKey[0] === "cms") {
      if (select) return { data: select(mockCms.data) };
      if (mockCms) return mockCms;
      return {
        data: {
          sections: [],
          department_visuals: [{
            slug: "batik",
            image_url: "/api/v1/cms/media/file/asset-123",
          }],
        },
        isSuccess: true,
        isLoading: false,
        isError: false,
      };
    }
    return { data: { items: mockProducts }, isSuccess: true, isLoading: false, isError: false };
  },
}));
jest.mock("react-router-dom", () => ({
  useParams: () => ({ slug: "cerita" }),
  Link: ({ children, to, ...props }) => <a href={to} {...props}>{children}</a>,
}), { virtual: true });
jest.mock("@/i18n", () => ({ useI18n: () => ({ locale: "id", t: (key) => key }) }));
jest.mock("@/lib/api", () => ({ getCatalogTree: jest.fn(), getCmsBundle: jest.fn(), getProducts: jest.fn() }));
jest.mock("@/components/common/ProductRail", () => () => null);
jest.mock("@/components/common/ErrorState", () => () => <p role="alert">Failed</p>);

let root;
let container;

beforeEach(() => {
  mockCatalog = undefined;
  mockCms = undefined;
  mockSelectedQuery = undefined;
  mockProducts = [];
  getProducts.mockReset();
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

test("empty catalog and CMS show only the empty state with a link to browse the shop", async () => {
  mockCatalog = [];
  mockCms = { data: {}, isSuccess: true };
  await act(async () => root.render(<HomePage />));
  expect(container.querySelector('[data-testid="home-empty"] a').getAttribute("href")).toBe("/shop");
  expect(container.querySelector('img, video, [data-testid="home-hero"], [data-testid="home-departments"]')).toBeNull();
});

test("CMS order and translated headings apply to published and previewed sections", async () => {
  const row = (key, order, title) => ({
    id: key, key, sort_order: order, translations: { en: { title } }, payload: { product_ids: ["product-id"] },
  });
  mockProducts = [{ id: "product-id", slug: "sample" }];
  mockCms = { isSuccess: true, data: { sections: [
    row("best_sellers", 90, "Last"), row("new_arrivals", 1, "First"), row("categories", 50, "Middle"),
    row("departments", 0, "Legacy"), row("footer", 0, "Not a row"),
  ] } };
  const headings = () => Array.from(container.querySelectorAll("h2"), (node) => node.textContent);
  await act(async () => root.render(<HomePage />));
  expect(headings()).toEqual(["First", "Middle", "Last"]);
  const preview = { ...row("best_sellers", 0, "Draft"), slug: "best_sellers" };
  await act(async () => root.render(<HomePage previewSection={preview} previewLocale="en" />));
  expect(headings()).toEqual(["Draft", "First", "Middle"]);
  mockCms.data.sections[0] = preview;
  await act(async () => root.render(<HomePage />));
  expect(headings()).toEqual(["Draft", "First", "Middle"]);
});

test("hidden departments stay hidden even if there are active departments", async () => {
  mockCms = { isSuccess: true, data: { hidden_sections: ["categories"] } };
  await act(async () => root.render(<HomePage />));
  expect(container.querySelector('[data-testid="home-departments"]')).toBeNull();
});

test("story with full body opens a published article and preserves the separate CTA", async () => {
  mockCms = { isSuccess: true, data: { stories: [{
    id: "s1", slug: "cerita", cta_url: "/shop",
    translations: { id: { title: "Judul", description: "Ringkasan", body: "Bacaan lengkap", cta_label: "Belanja" } },
  }] } };
  await act(async () => root.render(<HomePage />));
  expect(container.querySelector("h3 a").getAttribute("href")).toBe("/stories/cerita");
  expect(container.querySelector('[data-testid="editorial-cta-cerita"]').getAttribute("href")).toBe("/shop");
  await act(async () => root.render(<CmsPublicPage story />));
  expect(container.textContent).toContain("Bacaan lengkap");
  expect(container.querySelector("article a").getAttribute("href")).toBe("/shop");
});

test("four full CMS rows and a hero stay within API query limits", async () => {
  const ids = Array.from({ length: 97 }, (_, index) => String(index).padStart(40, "0"));
  mockCms = { isSuccess: true, data: {
    hero: { payload: { product_id: ids[96] } },
    sections: ["best_sellers", "new_arrivals", "skincare", "daily_style"].map((key, index) => ({
      key, payload: { product_ids: ids.slice(index * 24, index * 24 + 24) },
    })),
  } };
  getProducts.mockImplementation(async (params) => ({ items: params.ids.split(",") }));
  await act(async () => root.render(<HomePage />));
  expect((await mockSelectedQuery()).items).toEqual(ids);
  for (const [params] of getProducts.mock.calls) {
    expect(params.ids.length).toBeLessThanOrEqual(2200);
    expect(params.limit).toBeLessThanOrEqual(60);
  }
});

test("CMS failure offers retry instead of a fake hero or placeholder catalog", async () => {
  mockCatalog = [];
  mockCms = { isError: true };
  await act(async () => root.render(<HomePage />));
  expect(container.querySelector('[role="alert"]')).not.toBeNull();
  expect(container.querySelector('img, [data-testid="home-hero"], [data-testid="home-empty"]')).toBeNull();
});

test("department without a visual does not load an old static image", async () => {
  mockCms = { data: {}, isSuccess: true };
  await act(async () => root.render(<HomePage />));
  const link = container.querySelector('[data-testid="department-card-batik"]');
  expect(link.getAttribute("href")).toBe("/shop?department=batik");
  expect(link.querySelector("img")).toBeNull();
  expect(container.querySelector('[data-testid="home-empty"]')).toBeNull();
});

test("published banner, text hero and story display without homepage section records", async () => {
  mockCatalog = [];
  mockCms = { isSuccess: true, data: {
    hero: { translations: { id: { title: "Toko baru" } } },
    banners: [{ id: "promo", translations: { id: { title: "Promo baru" } } }],
    stories: [{ id: "story", slug: "story", translations: { id: { title: "Cerita baru" } } }],
  } };
  await act(async () => root.render(<HomePage />));
  expect(container.querySelector('[data-testid="home-hero"]').textContent).toContain("Toko baru");
  expect(container.querySelector('[data-testid="home-cms-banners"]').textContent).toContain("Promo baru");
  expect(container.querySelector('[data-testid="home-editorial"]').textContent).toContain("Cerita baru");
  expect(container.querySelector('img, [data-testid="home-empty"]')).toBeNull();
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});

test("shows the uploaded department image without a coming-soon badge when no products exist", async () => {
  await act(async () => root.render(<HomePage />));

  const image = container.querySelector('[data-testid="department-card-batik"] img');
  expect(image).not.toBeNull();
  expect(image.getAttribute("src")).toContain("/api/v1/cms/media/file/asset-123");
  expect(container.querySelector('[data-testid="department-card-batik"]').textContent).not.toContain("Segera hadir");
});
