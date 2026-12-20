import { act } from "react";
import { createRoot } from "react-dom/client";
import AdminCategoriesPage from "./AdminCategoriesPage";
import { createAdminCategory } from "@/lib/api";

let mockData;
const mockSetSearchParams = jest.fn();
const mockQueryClient = { invalidateQueries: jest.fn() };
jest.mock("@tanstack/react-query", () => ({
  useQuery: () => ({ data: mockData }),
  useQueryClient: () => mockQueryClient,
}));
jest.mock("react-router-dom", () => ({
  Link: ({ to, children }) => <a href={to}>{children}</a>,
  useSearchParams: () => [new URLSearchParams(), mockSetSearchParams],
}), { virtual: true });
jest.mock("@/lib/api", () => ({
  createAdminCategory: jest.fn(),
  getAdminCategories: jest.fn(),
}));
jest.mock("sonner", () => ({ toast: { success: jest.fn(), error: jest.fn() } }));

let root;
let container;
const find = (id) => document.querySelector(`[data-testid="${id}"]`);

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  mockData = { items: [] };
  jest.clearAllMocks();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});

const addNode = async (buttonId, name) => {
  await act(async () => find(buttonId).click());
  await act(async () => {
    const input = find("category-name-en");
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, name);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => find("category-save").click());
};

test("an empty catalog can be populated with a department and a category of the same name", async () => {
  await act(async () => root.render(<AdminCategoriesPage />));
  expect(container.textContent).toContain("Katalog masih kosong");
  await addNode("catalog-add-department", "Office Equipment");
  const department = createAdminCategory.mock.calls[0][0];
  expect(department).toMatchObject({
    slug: "office-equipment", department: "office-equipment", kind: "department",
    parent_id: null, is_active: true,
  });
  expect(mockSetSearchParams).toHaveBeenCalledWith({ department: "office-equipment" }, { replace: true });
  mockData = { items: [{ ...department, id: "dep-12345678" }] };
  await act(async () => root.render(<AdminCategoriesPage />));
  await addNode("catalog-add-direct-category", "Office Equipment");
  const category = createAdminCategory.mock.calls[1][0];
  expect(category).toMatchObject({
    slug: "office-equipment-2", department: "office-equipment", kind: "category",
    parent_id: "dep-12345678", is_active: true,
  });
  mockData = { items: [...mockData.items, { ...category, id: "cat-12345678" }] };
  await act(async () => root.render(<AdminCategoriesPage />));
  expect(container.querySelector('a[href="/products/new"]')).not.toBeNull();
});

test("auto-generated department slugs respect the backend length limit", async () => {
  await act(async () => root.render(<AdminCategoriesPage />));
  await addNode("catalog-add-department", "A".repeat(60));
  expect(createAdminCategory.mock.calls[0][0].slug).toBe("a".repeat(50));
});
