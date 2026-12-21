import { act } from "react";
import { createRoot } from "react-dom/client";
import { deleteCmsContent, restoreCmsRevision, setCmsContentStatus, updateCmsContent } from "@/lib/api";
import CmsContentEditPage from "./CmsContentEditPage";
import { CmsHelpWorkspace, CmsHomepageWorkspace, CmsNavigationWorkspace, CmsStoriesWorkspace } from "./CmsContentWorkspacePages";

let mockEntry;
let mockType;
let mockWorkspace;
const mockClient = { invalidateQueries: jest.fn(), setQueryData: jest.fn() };

jest.mock("@tanstack/react-query", () => ({
  useQueryClient: () => mockClient,
  useQuery: ({ queryKey: [key, type] }) => {
    if (key === "cms-content-entry") return { data: mockEntry, refetch: async () => ({ data: mockEntry }) };
    if (key === "cms-revisions") return { data: [{ id: "r1", version_number: 1 }] };
    if (key === "cms-homepage-workspace") return { data: { items: mockWorkspace } };
    if (key === "cms-workspace") return { data: { items: mockWorkspace.filter((item) => item.content_type === type) } };
    return {};
  },
}));
jest.mock("react-router-dom", () => ({
  useNavigate: () => jest.fn(),
  useParams: () => ({ entryId: mockEntry?.id }),
  useSearchParams: () => [new URLSearchParams({ type: mockType })],
  Link: ({ to, ...props }) => <a href={to} {...props} />,
}), { virtual: true });
jest.mock("@/lib/api", () => ({
  updateCmsContent: jest.fn(), setCmsContentStatus: jest.fn(), restoreCmsRevision: jest.fn(), deleteCmsContent: jest.fn(),
}));
jest.mock("sonner", () => ({ toast: { success: jest.fn(), error: jest.fn() } }));

let root;
let container;
const byId = (id) => container.querySelector('[data-testid="' + id + '"]');
const click = async (id) => act(async () => byId(id).click());
const editName = async () => act(async () => {
  const input = byId("cms-field-name");
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "Local draft");
  input.dispatchEvent(new Event("input", { bubbles: true }));
});

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.clearAllMocks();
  jest.spyOn(window, "confirm").mockReturnValue(true);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  mockWorkspace = [];
  mockType = "banner";
  mockEntry = {
    id: "content", revision: 0, content_type: "faq_item", internal_name: "Before", status: "draft",
    translations: { en: { title: "Question", body: "Answer" } },
  };
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  jest.restoreAllMocks();
});

test("only English and Indonesian tabs and fields survive a legacy draft save", async () => {
  mockEntry.translations.ru = { title: "Retired" };
  mockEntry.translations.uz = { title: "Retired" };
  updateCmsContent.mockResolvedValueOnce({ ...mockEntry, revision: 1 });
  await act(async () => root.render(<CmsContentEditPage />));
  expect(byId("cms-locale-ru")).toBeNull();
  expect(byId("cms-locale-uz")).toBeNull();
  await click("cms-locale-id");
  await click("cms-locale-en");
  await editName();
  await click("cms-save");
  expect(Object.keys(updateCmsContent.mock.calls[0][1].translations).sort()).toEqual(["en", "id"]);
});

test("a conflict leaves local work intact until the editor explicitly reloads", async () => {
  updateCmsContent.mockRejectedValueOnce({ response: { data: { detail: { error: "cms_revision_conflict" } } } });
  await act(async () => root.render(<CmsContentEditPage />));
  await editName();
  await click("cms-save");
  expect(updateCmsContent.mock.calls[0][1]).toMatchObject({ expected_revision: 0, internal_name: "Local draft" });
  expect(byId("cms-conflict")).not.toBeNull();
  expect(byId("cms-save").disabled).toBe(true);
  expect(byId("cms-action-publish").disabled).toBe(true);
  mockEntry = { ...mockEntry, revision: 1, internal_name: "Other editor" };
  await act(async () => root.render(<CmsContentEditPage />));
  expect(byId("cms-field-name").value).toBe("Local draft");
  await act(async () => byId("cms-conflict").querySelector("button").click());
  expect(byId("cms-field-name").value).toBe("Other editor");
  expect(byId("cms-conflict")).toBeNull();
});

test("background refetch does not silently replace a dirty working copy", async () => {
  await act(async () => root.render(<CmsContentEditPage />));
  await editName();
  mockEntry = { ...mockEntry, revision: 2, internal_name: "Incoming data" };
  await act(async () => root.render(<CmsContentEditPage />));
  expect(byId("cms-field-name").value).toBe("Local draft");
  expect(byId("cms-save").disabled).toBe(true);
  expect(byId("cms-restore-1").disabled).toBe(true);
});

test("publishing unsaved changes uses the revision returned by the draft save", async () => {
  updateCmsContent.mockResolvedValueOnce({ ...mockEntry, revision: 3 });
  setCmsContentStatus.mockResolvedValueOnce({ ...mockEntry, revision: 4, status: "published" });
  await act(async () => root.render(<CmsContentEditPage />));
  await editName();
  await click("cms-action-publish");
  expect(updateCmsContent.mock.calls[0][1].expected_revision).toBe(0);
  expect(setCmsContentStatus).toHaveBeenCalledWith("content", "publish", 3);
  restoreCmsRevision.mockResolvedValueOnce({ ...mockEntry, revision: 5, status: "published" });
  await click("cms-restore-1");
  expect(restoreCmsRevision).toHaveBeenCalledWith("content", "r1", 4);
});

test("immediate hero publish and permanent deletion check the loaded revision", async () => {
  mockEntry = { ...mockEntry, revision: 7, content_type: "hero", status: "published" };
  updateCmsContent.mockResolvedValueOnce({ ...mockEntry, revision: 8 });
  await act(async () => root.render(<CmsContentEditPage />));
  await editName();
  await click("cms-save");
  expect(updateCmsContent).toHaveBeenCalledWith("content", expect.objectContaining({ expected_revision: 7 }), { publishImmediately: true });
  setCmsContentStatus.mockResolvedValueOnce({ ...mockEntry, revision: 9, status: "archived" });
  await click("cms-action-archive");
  await click("cms-delete");
  expect(deleteCmsContent).toHaveBeenCalledWith("content", 9);
});

test("new homepage editor only offers configurable rows and hides the product picker for departments", async () => {
  mockEntry = null;
  mockType = "homepage_section";
  await act(async () => root.render(<CmsContentEditPage />));
  const select = byId("cms-field-slug");
  expect(Array.from(select.options, (item) => item.value)).toEqual(["", "categories", "best_sellers", "new_arrivals", "skincare", "daily_style"]);
  await act(async () => { select.value = "categories"; select.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(byId("cms-editor-catalog-products")).toBeNull();
  await act(async () => { select.value = "new_arrivals"; select.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(byId("cms-editor-catalog-products")).not.toBeNull();
});

test("an unavailable product can be removed independently from a curated section", async () => {
  mockEntry = {
    ...mockEntry, content_type: "homepage_section", slug: "best_sellers",
    payload: { product_ids: ["unavailable", "active"] },
  };
  updateCmsContent.mockResolvedValueOnce({ ...mockEntry, revision: 1 });
  await act(async () => root.render(<CmsContentEditPage />));
  await click("cms-selected-remove-unavailable");
  await click("cms-save");
  expect(updateCmsContent.mock.calls[0][1].payload.product_ids).toEqual(["active"]);
});

test("workspace links open the right type and expose the footer items and text", async () => {
  mockWorkspace = ["nav_item", "footer_group", "footer_item", "footer_text"].map((type) => ({
    id: type, content_type: type, internal_name: "Edit " + type, status: "draft",
  }));
  await act(async () => root.render(<CmsNavigationWorkspace />));
  const link = (url) => container.querySelector('a[href="' + url + '"]');
  for (const { id } of mockWorkspace) {
    expect(link("/cms/" + id)).not.toBeNull();
    expect(link("/cms/new?type=" + id)).not.toBeNull();
  }
  await act(async () => root.render(<CmsHelpWorkspace />));
  for (const type of ["faq_item", "page", "announcement"]) expect(link("/cms/new?type=" + type)).not.toBeNull();
  await act(async () => root.render(<CmsStoriesWorkspace />));
  expect(link("/cms/new?type=story")).not.toBeNull();
});

test("homepage workspace reflects CMS priorities and links to department settings", async () => {
  mockWorkspace = ["best_sellers", "new_arrivals", "categories"].map((slug, index) => ({
    id: slug, content_type: "homepage_section", slug, sort_order: [90, 1, 10][index], status: "published",
  }));
  await act(async () => root.render(<CmsHomepageWorkspace />));
  const links = Array.from(container.querySelectorAll('[data-testid^="cms-homepage-row-"] a'), (item) => item.getAttribute("href"));
  expect(links.filter((url) => url && !url.startsWith("/cms/new?"))).toEqual(["/cms/new_arrivals", "/cms/categories", "/cms/best_sellers"]);
});
