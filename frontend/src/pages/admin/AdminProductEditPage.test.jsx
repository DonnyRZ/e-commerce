import { act } from "react";
import { createRoot } from "react-dom/client";
import AdminProductEditPage from "./AdminProductEditPage";
import { createAdminProduct, saveAdminProductEditor } from "@/lib/api";

let mockProduct;
let mockCategories;
const mockQueryClient = {
  invalidateQueries: jest.fn(),
  setQueryData: jest.fn(),
};
const mockNavigate = jest.fn();

jest.mock("@tanstack/react-query", () => ({
  useQuery: (options) => options.queryKey[0] === "admin-categories"
    ? { data: mockCategories, isLoading: false }
    : { data: mockProduct, isLoading: false },
  useQueryClient: () => mockQueryClient,
}));
jest.mock("react-router-dom", () => ({
  Link: ({ children, to, ...props }) => <a href={to} {...props}>{children}</a>,
  useNavigate: () => mockNavigate,
  useParams: () => ({ productId: mockProduct?.id }),
}), { virtual: true });
jest.mock("@/lib/api", () => ({
  createAdminProduct: jest.fn(),
  deleteAdminProduct: jest.fn(),
  deleteAdminVariant: jest.fn(),
  getAdminCategories: jest.fn(),
  getAdminProduct: jest.fn(),
  saveAdminProductEditor: jest.fn(),
  uploadCmsMedia: jest.fn(),
}));
jest.mock("sonner", () => ({ toast: {
  error: jest.fn(),
  success: jest.fn(),
  warning: jest.fn(),
} }));

const product = (overrides = {}) => ({
  id: "product-12345678",
  revision: 1,
  category_id: "category-12345678",
  product_type: "apparel",
  brand: "Original",
  base_price: 100000,
  compare_at_price: null,
  status: "draft",
  attributes: {},
  tags: [],
  media: [],
  translations: { en: { name: "Product name", short_description: "", description: "" } },
  variants: [{
    id: "variant-12345678",
    sku: "TEST-S",
    option_values: { size: "S" },
    stock_quantity: 3,
    price_override: null,
    sale_price_override: null,
    media_id: null,
    image_url: "",
    is_active: true,
  }],
  ...overrides,
});

let root;
let container;

const change = async (selector, value) => {
  const input = container.querySelector(selector);
  await act(async () => {
    const setter = Object.getOwnPropertyDescriptor(input.constructor.prototype, "value").set;
    setter.call(input, value);
    input.dispatchEvent(new Event(input.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
  });
};

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  mockProduct = product();
  mockCategories = { items: [{
    id: "category-12345678",
    kind: "category",
    slug: "tools",
    department: "equipment",
    is_leaf: true,
    is_active: true,
    translations: { en: { name: "Tools" } },
  }] };
  createAdminProduct.mockReset().mockResolvedValue({ id: "product-created", revision: 1 });
  mockNavigate.mockReset();
  mockQueryClient.invalidateQueries.mockReset();
  mockQueryClient.setQueryData.mockReset();
  saveAdminProductEditor.mockReset();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});

test("new products point to category setup while the catalog is empty", async () => {
  mockProduct = undefined;
  mockCategories = { items: [] };
  await act(async () => root.render(<AdminProductEditPage />));
  expect(container.querySelector('[data-testid="editor-empty-categories"] a').getAttribute("href")).toBe("/categories");
  expect(container.querySelector('[data-testid="editor-save"]')).toBeNull();
});

const startNewProduct = async () => {
  mockProduct = undefined;
  await act(async () => root.render(<AdminProductEditPage />));
  await change("#editor-category", "category-12345678");
  await change("#editor-name-en", "Drill");
  await change("#editor-base-price", "100000");
};

test.each(["equipment", "shoe"])("new products in %s can be saved without a size", async (department) => {
  mockCategories.items[0].department = department;
  mockCategories.items[0].legacy_size_required = department === "shoe";
  await startNewProduct();
  await act(async () => container.querySelector('[data-testid="editor-save"]').click());
  expect(createAdminProduct).toHaveBeenCalledWith(expect.objectContaining({
    category_id: "category-12345678",
    product_type: "general",
    variants: [expect.objectContaining({ sku: expect.any(String), option_values: {} })],
  }));
});

test("multiple active variants require distinct options before saving", async () => {
  await startNewProduct();
  await act(async () => container.querySelector('[data-testid="editor-add-variant"]').click());
  const save = () => act(async () => container.querySelector('[data-testid="editor-save"]').click());
  await save();
  await change("#variant-size-0", "12V");
  await change("#variant-size-1", "12V");
  await save();
  expect(createAdminProduct).not.toHaveBeenCalled();
  await change("#variant-size-1", "18V");
  await save();
  expect(createAdminProduct.mock.calls[0][0].variants.map((v) => v.option_values)).toEqual([{ size: "12V" }, { size: "18V" }]);
});

test("a background refetch warns but never replaces unsaved editor fields", async () => {
  await act(async () => root.render(<AdminProductEditPage />));
  await change('[data-testid="editor-brand"]', "My unsaved draft");

  mockProduct = product({ revision: 2, brand: "Saved by another admin" });
  await act(async () => root.render(<AdminProductEditPage />));

  expect(container.querySelector('[data-testid="editor-brand"]').value).toBe("My unsaved draft");
  expect(container.querySelector('[data-testid="product-remote-update-warning"]').textContent)
    .toContain("Your unsaved draft is still here");
});

test("stale saves show a comparison and overwrite only after an explicit choice", async () => {
  await act(async () => root.render(<AdminProductEditPage />));
  await change('[data-testid="editor-brand"]', "My deliberate draft");

  const latest = product({ revision: 2, brand: "Boss's saved version" });
  const saved = product({ revision: 3, brand: "My deliberate draft" });
  saveAdminProductEditor
    .mockRejectedValueOnce({ response: { status: 409, data: { detail: { error: "product_changed", current: latest } } } })
    .mockResolvedValueOnce(saved);

  await act(async () => {
    container.querySelector('[data-testid="editor-save"]').click();
    await Promise.resolve();
  });

  expect(container.querySelector('[data-testid="product-conflict-dialog"]')).not.toBeNull();
  expect(container.textContent).toContain("Boss's saved version");
  expect(container.querySelector('[data-testid="editor-brand"]').value).toBe("My deliberate draft");
  expect(saveAdminProductEditor.mock.calls[0][1]).toMatchObject({
    brand: "My deliberate draft",
    expected_revision: 1,
    overwrite_confirmed: false,
  });

  await act(async () => {
    container.querySelector('[data-testid="product-conflict-overwrite"]').click();
    await Promise.resolve();
  });

  expect(saveAdminProductEditor).toHaveBeenCalledTimes(2);
  expect(saveAdminProductEditor.mock.calls[1][1]).toMatchObject({
    brand: "My deliberate draft",
    expected_revision: 2,
    overwrite_confirmed: true,
    overwrote_revision: 1,
  });
  expect(container.querySelector('[data-testid="product-conflict-dialog"]')).toBeNull();
  expect(container.querySelector('[data-testid="editor-brand"]').value).toBe("My deliberate draft");
});
