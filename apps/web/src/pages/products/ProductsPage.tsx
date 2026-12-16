import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Package } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import {
  createOffer,
  createProduct,
  deleteOffer,
  deleteProduct,
  getActiveOrgTemplate,
  listOffers,
  listProducts,
  updateOffer,
  updateProduct,
} from "../../api/endpoints";
import type {
  DiscountType,
  OfferOut,
  ProductKind,
  ProductOut,
  ProductPropertySchemaSpec,
  ProductSort,
  ProductStatus,
} from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Input } from "../../components/ui/Input";
import { LoadingState } from "../../components/ui/LoadingState";
import { PageHeader } from "../../components/ui/PageHeader";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

function formatLocalDateTimeInput(timestampMs: number): string {
  const local = new Date(timestampMs - new Date(timestampMs).getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

function parseAttributeInput(
  spec: ProductPropertySchemaSpec,
  rawVal: unknown,
): string | number | boolean | string[] | undefined {
  if (spec.type === "boolean") {
    return Boolean(rawVal);
  }
  const text = String(rawVal ?? "").trim();
  if (!text) {
    return undefined;
  }
  if (spec.type === "integer") {
    const num = Number.parseInt(text, 10);
    return Number.isNaN(num) ? undefined : num;
  }
  if (spec.type === "number") {
    const num = Number.parseFloat(text);
    return Number.isNaN(num) ? undefined : num;
  }
  if (spec.type === "array") {
    return text
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  }
  return text;
}

export function ProductsPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const orgId = user?.active_org_id ?? "";
  const canWrite = hasPermission(user?.role, "catalog:write");
  const canReadTemplate = hasPermission(user?.role, "org:read");

  const [searchQ, setSearchQ] = useState("");
  const [kindFilter, setKindFilter] = useState<"" | ProductKind>("");
  const [statusFilter, setStatusFilter] = useState<"" | ProductStatus>("");
  const [sortBy, setSortBy] = useState<ProductSort>("newest");

  const [editingProduct, setEditingProduct] = useState<ProductOut | null>(null);
  const [formKind, setFormKind] = useState<ProductKind>("product");
  const [formSku, setFormSku] = useState("");
  const [formName, setFormName] = useState("");
  const [formDescription, setFormDescription] = useState("");
  const [formPrice, setFormPrice] = useState("0");
  const [formCurrency, setFormCurrency] = useState("USD");
  const [formStatus, setFormStatus] = useState<ProductStatus>("active");
  const [formAttributes, setFormAttributes] = useState<Record<string, unknown>>({});
  const [productSaved, setProductSaved] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const [offerTitle, setOfferTitle] = useState("");
  const [offerProductId, setOfferProductId] = useState("");
  const [offerType, setOfferType] = useState<DiscountType>("percent");
  const [offerValue, setOfferValue] = useState("10");
  const [offerFrom, setOfferFrom] = useState(() =>
    formatLocalDateTimeInput(Date.now() - 60_000),
  );
  const [offerUntil, setOfferUntil] = useState(() =>
    formatLocalDateTimeInput(Date.now() + 7 * 86_400_000),
  );
  const [activeOnlyOffers, setActiveOnlyOffers] = useState(false);
  const [confirmDeleteProd, setConfirmDeleteProd] = useState<ProductOut | null>(null);
  const [confirmDeleteOffer, setConfirmDeleteOffer] = useState<OfferOut | null>(null);
  const [pendingOfferActionId, setPendingOfferActionId] = useState<string | null>(null);
  const [offerFormError, setOfferFormError] = useState<string | null>(null);

  const activeOrgRef = useRef(orgId);
  useEffect(() => {
    activeOrgRef.current = orgId;
  }, [orgId]);
  const prevOrgRef = useRef(orgId);
  const pendingSaveOrgRef = useRef(orgId);
  const pendingDeleteOrgRef = useRef(orgId);
  const pendingOfferOrgRef = useRef(orgId);

  const productsQuery = useQuery({
    queryKey: ["org", orgId, "products", { searchQ, kindFilter, statusFilter, sortBy }],
    queryFn: () =>
      listProducts({
        q: searchQ.trim() || undefined,
        kind: kindFilter || undefined,
        status: statusFilter || undefined,
        sort: sortBy,
        limit: 100,
      }),
    enabled: Boolean(orgId),
  });

  const offersQuery = useQuery({
    queryKey: ["org", orgId, "offers", { activeOnlyOffers }],
    queryFn: () => listOffers({ active_only: activeOnlyOffers }),
    enabled: Boolean(orgId),
  });

  const orgTemplateQuery = useQuery({
    queryKey: ["org", orgId, "template"],
    queryFn: getActiveOrgTemplate,
    enabled: Boolean(orgId) && canReadTemplate,
  });

  const schemaProps = orgTemplateQuery.data?.effective_product_schema.properties ?? {};
  const requiredAttrs = orgTemplateQuery.data?.effective_product_schema.required ?? [];

  function resetProductForm() {
    setEditingProduct(null);
    setFormKind("product");
    setFormSku("");
    setFormName("");
    setFormDescription("");
    setFormPrice("0");
    setFormCurrency("USD");
    setFormStatus("active");
    setFormAttributes({});
    setFormError(null);
  }

  function startEdit(item: ProductOut) {
    setEditingProduct(item);
    setFormKind(item.kind);
    setFormSku(item.sku);
    setFormName(item.name);
    setFormDescription(item.description);
    setFormPrice(String(item.price));
    setFormCurrency(item.currency);
    setFormStatus(item.status);
    setFormAttributes(item.attributes);
    setProductSaved(null);
    setFormError(null);
  }

  const saveProductMutation = useMutation({
    mutationFn: async () => {
      pendingSaveOrgRef.current = orgId;
      const cleanedSku = formSku.trim();
      const cleanedName = formName.trim();
      const parsedPrice = Number.parseFloat(formPrice);
      if (!cleanedSku || cleanedName.length < 2 || Number.isNaN(parsedPrice) || parsedPrice < 0) {
        throw new Error("Please enter a valid SKU, name (2+ chars), and non-negative price.");
      }

      const typedAttrs: Record<string, unknown> = {};
      for (const [key, spec] of Object.entries(schemaProps)) {
        const parsed = parseAttributeInput(spec, formAttributes[key]);
        if (parsed !== undefined) {
          typedAttrs[key] = parsed;
        }
      }
      // Preserve existing attribute keys if user lacks org:read to load schema.
      if (Object.keys(schemaProps).length === 0) {
        Object.assign(typedAttrs, formAttributes);
      }

      if (editingProduct) {
        return updateProduct(editingProduct.id, {
          kind: formKind,
          sku: cleanedSku,
          name: cleanedName,
          description: formDescription.trim(),
          price: parsedPrice,
          currency: formCurrency.trim().toUpperCase(),
          status: formStatus,
          attributes: typedAttrs,
        });
      }
      return createProduct({
        kind: formKind,
        sku: cleanedSku,
        name: cleanedName,
        description: formDescription.trim(),
        price: parsedPrice,
        currency: formCurrency.trim().toUpperCase(),
        status: formStatus,
        attributes: typedAttrs,
      });
    },
    onSuccess: async (saved) => {
      const requestOrgId = pendingSaveOrgRef.current;
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "products"] });
      if (activeOrgRef.current !== requestOrgId) {
        return;
      }
      setProductSaved(`${saved.name} (${saved.sku})`);
      resetProductForm();
    },
    onError: (err) => {
      if (activeOrgRef.current !== pendingSaveOrgRef.current) {
        return;
      }
      setFormError(err instanceof Error ? err.message : "Could not save catalogue item.");
    },
  });

  const deleteProductMutation = useMutation({
    mutationFn: (productId: string) => {
      pendingDeleteOrgRef.current = orgId;
      return deleteProduct(productId);
    },
    onSuccess: async () => {
      const requestOrgId = pendingDeleteOrgRef.current;
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "products"] });
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "offers"] });
      if (activeOrgRef.current !== requestOrgId) {
        return;
      }
      setConfirmDeleteProd(null);
    },
  });

  const createOfferMutation = useMutation({
    mutationFn: async () => {
      pendingOfferOrgRef.current = orgId;
      const cleanedTitle = offerTitle.trim();
      if (cleanedTitle.length < 2) {
        throw new Error("Offer title must be at least 2 characters.");
      }
      const fromDate = new Date(offerFrom);
      const untilDate = new Date(offerUntil);
      if (Number.isNaN(fromDate.getTime()) || Number.isNaN(untilDate.getTime())) {
        throw new Error("Please select valid start and end timestamps for the offer.");
      }
      if (untilDate <= fromDate) {
        throw new Error("Valid until date must be strictly after valid from.");
      }
      const valNum = Number.parseFloat(offerValue);
      if (Number.isNaN(valNum) || valNum < 0 || (offerType === "percent" && valNum > 100)) {
        throw new Error("Enter a valid non-negative discount value (0-100 for %).");
      }
      return createOffer({
        product_id: offerProductId || null,
        title: cleanedTitle,
        discount_type: offerType,
        discount_value: valNum,
        valid_from: fromDate.toISOString(),
        valid_until: untilDate.toISOString(),
        is_active: true,
      });
    },
    onSuccess: async () => {
      const requestOrgId = pendingOfferOrgRef.current;
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "offers"] });
      if (activeOrgRef.current !== requestOrgId) {
        return;
      }
      setOfferTitle("");
      setOfferFormError(null);
    },
    onError: (err) => {
      if (activeOrgRef.current !== pendingOfferOrgRef.current) {
        return;
      }
      setOfferFormError(err instanceof Error ? err.message : "Could not create offer.");
    },
  });

  const toggleOfferMutation = useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) => {
      setPendingOfferActionId(id);
      return updateOffer(id, { is_active: isActive });
    },
    onSuccess: async (updated) => {
      await queryClient.invalidateQueries({ queryKey: ["org", updated.org_id, "offers"] });
    },
    onSettled: () => setPendingOfferActionId(null),
  });

  const deleteOfferMutation = useMutation({
    mutationFn: async (offerId: string) => {
      setPendingOfferActionId(offerId);
      const requestOrgId = orgId;
      await deleteOffer(offerId);
      return requestOrgId;
    },
    onSuccess: async (requestOrgId) => {
      setConfirmDeleteOffer(null);
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "offers"] });
    },
    onSettled: () => setPendingOfferActionId(null),
  });

  const { reset: resetSaveProduct } = saveProductMutation;
  const { reset: resetDeleteProduct } = deleteProductMutation;
  const { reset: resetCreateOffer } = createOfferMutation;
  const { reset: resetToggleOffer } = toggleOfferMutation;
  const { reset: resetDeleteOffer } = deleteOfferMutation;

  useEffect(() => {
    if (prevOrgRef.current === orgId) {
      return;
    }
    prevOrgRef.current = orgId;
    setSearchQ("");
    setKindFilter("");
    setStatusFilter("");
    setSortBy("newest");
    setEditingProduct(null);
    setFormKind("product");
    setFormSku("");
    setFormName("");
    setFormDescription("");
    setFormPrice("0");
    setFormCurrency("USD");
    setFormStatus("active");
    setFormAttributes({});
    setProductSaved(null);
    setFormError(null);
    setOfferTitle("");
    setOfferProductId("");
    setOfferType("percent");
    setOfferValue("10");
    setActiveOnlyOffers(false);
    setConfirmDeleteProd(null);
    setConfirmDeleteOffer(null);
    setPendingOfferActionId(null);
    setOfferFormError(null);
    resetSaveProduct();
    resetDeleteProduct();
    resetCreateOffer();
    resetToggleOffer();
    resetDeleteOffer();
  }, [
    orgId,
    resetSaveProduct,
    resetDeleteProduct,
    resetCreateOffer,
    resetToggleOffer,
    resetDeleteOffer,
  ]);

  useEffect(() => {
    if (!confirmDeleteProd) return;
    function onKeyDown(evt: KeyboardEvent) {
      if (evt.key === "Escape" && !deleteProductMutation.isPending) {
        setConfirmDeleteProd(null);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [confirmDeleteProd, deleteProductMutation.isPending]);

  if (productsQuery.isLoading) {
    return <LoadingState label="Loading product catalogue and offers..." />;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Authoritative Catalogue"
        title="Products, Services & Offers"
        subtitle="Authoritative organization catalogue validated by your active industry template schema."
        icon={Package}
        tone="teal"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Products & Offers" }]}
        badges={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="plum">Total items: {productsQuery.data?.total ?? 0}</Badge>
            <Badge tone="muted">CSV Bulk Import: Not yet available (Class B)</Badge>
          </div>
        }
      />

      {productsQuery.error ? (
        <Alert error={productsQuery.error} onRetry={() => void productsQuery.refetch()} />
      ) : null}
      {deleteProductMutation.error ? <Alert error={deleteProductMutation.error} /> : null}
      {productSaved ? (
        <Alert variant="success" title="Catalogue item saved">
          Saved authoritative entry for {productSaved}.
        </Alert>
      ) : null}

      <section className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs sm:p-6">
        <div className="grid gap-3 md:grid-cols-4">
          <Input
            label="Search catalogue"
            placeholder="Search by SKU or name..."
            value={searchQ}
            onChange={(e) => setSearchQ(e.target.value)}
          />
          <label className="block text-sm font-semibold text-[#221933]">
            <span>Kind</span>
            <select
              id="products-filter-kind"
              name="filterKind"
              aria-label="Filter by kind"
              value={kindFilter}
              onChange={(e) => setKindFilter(e.target.value as "" | ProductKind)}
              className="mt-1.5 block w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
            >
              <option value="">All kinds</option>
              <option value="product">Product</option>
              <option value="service">Service</option>
            </select>
          </label>
          <label className="block text-sm font-semibold text-[#221933]">
            <span>Status</span>
            <select
              id="products-filter-status"
              name="filterStatus"
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as "" | ProductStatus)}
              className="mt-1.5 block w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
            >
              <option value="">All statuses</option>
              <option value="active">Active</option>
              <option value="draft">Draft</option>
              <option value="archived">Archived</option>
            </select>
          </label>
          <label className="block text-sm font-semibold text-[#221933]">
            <span>Sort</span>
            <select
              id="products-sort"
              name="sort"
              aria-label="Sort products"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as ProductSort)}
              className="mt-1.5 block w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
            >
              <option value="newest">Newest first</option>
              <option value="name_asc">Name (A–Z)</option>
              <option value="price_asc">Price (low–high)</option>
              <option value="price_desc">Price (high–low)</option>
            </select>
          </label>
        </div>

        {(productsQuery.data?.items ?? []).length === 0 ? (
          <div className="rounded-xl border border-dashed border-[#d4cab9] bg-[#faf8f5] p-6 text-center text-sm text-[#554c66]">
            No products or services match your current filters.{" "}
            {canWrite ? "Add your first authoritative item below." : ""}
          </div>
        ) : (
          <div
            tabIndex={0}
            role="region"
            aria-label="Catalogue items table"
            className="overflow-x-auto rounded-xl border border-[#e5ded1] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9]"
          >
            <table className="min-w-full divide-y divide-[#e5ded1] text-left text-sm">
              <thead className="bg-[#f3efe8] text-xs font-bold uppercase text-[#4e465c]">
                <tr>
                  <th className="px-3.5 py-3">SKU</th>
                  <th className="px-3.5 py-3">Name</th>
                  <th className="px-3.5 py-3">Kind</th>
                  <th className="px-3.5 py-3">Price</th>
                  <th className="px-3.5 py-3">Status</th>
                  <th className="px-3.5 py-3">Attributes</th>
                  {canWrite ? <th className="px-3.5 py-3 text-right">Actions</th> : null}
                </tr>
              </thead>
              <tbody className="divide-y divide-[#efe8dc] bg-[#fffdf9]">
                {(productsQuery.data?.items ?? []).map((item) => (
                  <tr key={item.id} className="transition hover:bg-[#faf8f5]">
                    <td className="px-3.5 py-2.5 font-mono text-xs text-[#3c344a]">{item.sku}</td>
                    <td className="px-3.5 py-2.5 font-semibold text-[#1c1726]">{item.name}</td>
                    <td className="px-3.5 py-2.5 capitalize text-[#554c66]">{item.kind}</td>
                    <td className="px-3.5 py-2.5 font-semibold text-[#1c1726] tabular-nums">
                      {item.currency} {item.price.toFixed(2)}
                    </td>
                    <td className="px-3.5 py-2.5">
                      <Badge
                        tone={
                          item.status === "active"
                            ? "teal"
                            : item.status === "draft"
                              ? "warning"
                              : "muted"
                        }
                      >
                        {item.status}
                      </Badge>
                    </td>
                    <td className="px-3.5 py-2.5 text-xs text-[#554c66]">
                      {Object.entries(item.attributes)
                        .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : String(v)}`)
                        .join(" • ") || "—"}
                    </td>
                    {canWrite ? (
                      <td className="px-3 py-2 text-right">
                        <div className="inline-flex gap-2">
                          <Button variant="secondary" onClick={() => startEdit(item)}>
                            Edit
                          </Button>
                          <Button
                            variant="danger"
                            onClick={() => setConfirmDeleteProd(item)}
                          >
                            Delete
                          </Button>
                        </div>
                      </td>
                    ) : null}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {canWrite ? (
        <section className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs sm:p-6">
          <div className="flex items-center justify-between">
            <h2 className="text-lg font-bold text-[#1c1726]">
              {editingProduct ? `Edit Item (${editingProduct.sku})` : "Add Product or Service"}
            </h2>
            {editingProduct ? (
              <Button variant="ghost" onClick={resetProductForm}>
                Cancel edit
              </Button>
            ) : null}
          </div>

          {saveProductMutation.error ? <Alert error={saveProductMutation.error} /> : null}
          {formError && !saveProductMutation.error ? (
            <Alert variant="error" title="Validation error">
              {formError}
            </Alert>
          ) : null}

          <div className="grid gap-4 md:grid-cols-3">
            <Input
              label="SKU (unique per org)"
              value={formSku}
              onChange={(e) => setFormSku(e.target.value)}
              placeholder="e.g. CAR-IONIQ5-AWD"
            />
            <Input
              label="Product / service name"
              value={formName}
              onChange={(e) => setFormName(e.target.value)}
              placeholder="e.g. Ioniq 5 Long Range"
            />
            <div className="grid grid-cols-2 gap-2">
              <label className="block text-sm font-semibold text-[#221933]">
                <span>Kind</span>
                <select
                  id="product-form-kind"
                  name="formKind"
                  aria-label="Item kind"
                  value={formKind}
                  onChange={(e) => setFormKind(e.target.value as ProductKind)}
                  className="mt-1.5 block w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                >
                  <option value="product">Product</option>
                  <option value="service">Service</option>
                </select>
              </label>
              <label className="block text-sm font-semibold text-[#221933]">
                <span>Status</span>
                <select
                  id="product-form-status"
                  name="formStatus"
                  aria-label="Item status"
                  value={formStatus}
                  onChange={(e) => setFormStatus(e.target.value as ProductStatus)}
                  className="mt-1.5 block w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                >
                  <option value="active">Active</option>
                  <option value="draft">Draft</option>
                  <option value="archived">Archived</option>
                </select>
              </label>
            </div>
            <Input
              label="Price"
              type="number"
              step="0.01"
              min="0"
              value={formPrice}
              onChange={(e) => setFormPrice(e.target.value)}
            />
            <Input
              label="Currency (ISO 3-letter)"
              maxLength={3}
              value={formCurrency}
              onChange={(e) => setFormCurrency(e.target.value.toUpperCase())}
            />
            <Input
              label="Description"
              value={formDescription}
              onChange={(e) => setFormDescription(e.target.value)}
            />
          </div>

          {Object.keys(schemaProps).length > 0 ? (
            <div className="space-y-3 border-t border-[#efe8dc] pt-4">
              <h3 className="text-sm font-bold text-[#221933]">
                Template Attributes ({orgTemplateQuery.data?.effective_template.name})
              </h3>
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {Object.entries(schemaProps).map(([key, spec]) => {
                  const isReq = requiredAttrs.includes(key);
                  const val = formAttributes[key];
                  if (spec.enum?.length) {
                    return (
                      <label key={key} className="block text-sm font-semibold text-[#221933]">
                        <span>
                          {spec.title}
                          {isReq ? " *" : ""}
                        </span>
                        <select
                          id={`product-attr-${key}`}
                          name={`product-attr-${key}`}
                          aria-label={spec.title}
                          value={String(val ?? "")}
                          onChange={(e) =>
                            setFormAttributes((prev) => ({ ...prev, [key]: e.target.value }))
                          }
                          className="mt-1.5 block w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                        >
                          <option value="">Select {spec.title}...</option>
                          {spec.enum.map((opt) => (
                            <option key={opt} value={opt}>
                              {opt}
                            </option>
                          ))}
                        </select>
                      </label>
                    );
                  }
                  if (spec.type === "boolean") {
                    return (
                      <label
                        key={key}
                        className="flex items-center gap-2 pt-6 text-sm font-medium text-[#3c344a]"
                      >
                        <input
                          id={`product-attr-${key}`}
                          name={`product-attr-${key}`}
                          type="checkbox"
                          checked={Boolean(val)}
                          onChange={(e) =>
                            setFormAttributes((prev) => ({ ...prev, [key]: e.target.checked }))
                          }
                          className="h-4 w-4 rounded border-[#d4cab9] accent-[#6d28d9]"
                        />
                        <span>
                          {spec.title}
                          {isReq ? " *" : ""}
                        </span>
                      </label>
                    );
                  }
                  return (
                    <Input
                      key={key}
                      label={`${spec.title}${isReq ? " *" : ""}`}
                      type={spec.type === "integer" || spec.type === "number" ? "number" : "text"}
                      value={Array.isArray(val) ? val.join(", ") : String(val ?? "")}
                      onChange={(e) =>
                        setFormAttributes((prev) => ({ ...prev, [key]: e.target.value }))
                      }
                    />
                  );
                })}
              </div>
            </div>
          ) : null}

          <Button
            type="button"
            isLoading={saveProductMutation.isPending}
            onClick={() => saveProductMutation.mutate()}
          >
            {editingProduct ? "Update catalogue item" : "Create catalogue item"}
          </Button>
        </section>
      ) : (
        <Alert variant="info" title="Read-only catalogue access">
          Your role has read-only access to products and offers. Contact an owner, admin, or manager
          to add or edit entries.
        </Alert>
      )}

      <section className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-bold text-[#1c1726]">Time-Bound Offers</h2>
          <label className="inline-flex items-center gap-2 text-xs font-medium text-[#3c344a]">
            <input
              id="offers-active-only"
              name="activeOnlyOffers"
              type="checkbox"
              checked={activeOnlyOffers}
              onChange={(e) => setActiveOnlyOffers(e.target.checked)}
              className="h-4 w-4 rounded border-[#d4cab9] accent-[#6d28d9]"
            />
            Show currently valid offers only
          </label>
        </div>

        {offersQuery.isLoading ? (
          <LoadingState label="Loading promotional offers..." />
        ) : offersQuery.error ? (
          <Alert error={offersQuery.error} onRetry={() => void offersQuery.refetch()} />
        ) : null}
        {deleteOfferMutation.error ? <Alert error={deleteOfferMutation.error} /> : null}
        {toggleOfferMutation.error ? <Alert error={toggleOfferMutation.error} /> : null}
        {!offersQuery.isLoading && (offersQuery.data ?? []).length === 0 ? (
          <p className="text-sm text-[#716784]">No promotional offers configured yet.</p>
        ) : !offersQuery.isLoading ? (
          <ul className="space-y-2.5">
            {(offersQuery.data ?? []).map((offer) => (
              <li
                key={offer.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#e5ded1] bg-[#faf8f5] px-4 py-3 text-sm"
              >
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-bold text-[#1c1726]">{offer.title}</span>
                    <Badge tone={offer.is_currently_valid ? "teal" : "muted"}>
                      {offer.is_currently_valid ? "Currently valid" : "Inactive / Expired"}
                    </Badge>
                  </div>
                  <p className="mt-1 text-xs text-[#554c66]">
                    {offer.discount_type === "percent"
                      ? `${offer.discount_value}% off`
                      : `${offer.discount_value} (${offer.discount_type})`}{" "}
                    • Window: {new Date(offer.valid_from).toLocaleDateString()} –{" "}
                    {new Date(offer.valid_until).toLocaleDateString()}
                  </p>
                </div>
                {canWrite ? (
                  <div className="inline-flex flex-wrap gap-2">
                    <Button
                      variant="secondary"
                      disabled={toggleOfferMutation.isPending || deleteOfferMutation.isPending}
                      isLoading={toggleOfferMutation.isPending && pendingOfferActionId === offer.id}
                      onClick={() =>
                        toggleOfferMutation.mutate({
                          id: offer.id,
                          isActive: !offer.is_active,
                        })
                      }
                    >
                      {offer.is_active ? "Pause offer" : "Activate offer"}
                    </Button>
                    <Button
                      variant="danger"
                      disabled={deleteOfferMutation.isPending || toggleOfferMutation.isPending}
                      isLoading={deleteOfferMutation.isPending && pendingOfferActionId === offer.id}
                      onClick={() => {
                        resetDeleteOffer();
                        setConfirmDeleteOffer(offer);
                      }}
                    >
                      Remove offer
                    </Button>
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}

        {canWrite ? (
          <div className="grid gap-3 border-t border-[#efe8dc] pt-4 md:grid-cols-3">
            {createOfferMutation.error ? (
              <div className="md:col-span-3">
                <Alert error={createOfferMutation.error} />
              </div>
            ) : null}
            {offerFormError && !createOfferMutation.error ? (
              <div className="md:col-span-3">
                <Alert variant="error" title="Offer validation error">
                  {offerFormError}
                </Alert>
              </div>
            ) : null}
            <Input
              label="Offer title"
              value={offerTitle}
              onChange={(e) => setOfferTitle(e.target.value)}
              placeholder="e.g. Festive Exchange Bonus"
            />
            <label className="block text-sm font-semibold text-[#221933]">
              <span>Target product (optional)</span>
              <select
                id="offer-target-product"
                name="offerProductId"
                aria-label="Target product"
                value={offerProductId}
                onChange={(e) => setOfferProductId(e.target.value)}
                className="mt-1.5 block w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
              >
                <option value="">All products in org</option>
                {(productsQuery.data?.items ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name} ({p.sku})
                  </option>
                ))}
              </select>
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="block text-sm font-semibold text-[#221933]">
                <span>Discount type</span>
                <select
                  id="offer-discount-type"
                  name="offerType"
                  aria-label="Discount type"
                  value={offerType}
                  onChange={(e) => setOfferType(e.target.value as DiscountType)}
                  className="mt-1.5 block w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                >
                  <option value="percent">Percent (%)</option>
                  <option value="fixed_amount">Fixed amount</option>
                  <option value="bundle">Bundle</option>
                </select>
              </label>
              <Input
                label="Value"
                type="number"
                min="0"
                step="0.01"
                value={offerValue}
                onChange={(e) => setOfferValue(e.target.value)}
              />
            </div>
            <Input
              label="Valid from"
              type="datetime-local"
              value={offerFrom}
              onChange={(e) => setOfferFrom(e.target.value)}
            />
            <Input
              label="Valid until"
              type="datetime-local"
              value={offerUntil}
              onChange={(e) => setOfferUntil(e.target.value)}
            />
            <div className="flex items-end">
              <Button
                type="button"
                isLoading={createOfferMutation.isPending}
                onClick={() => createOfferMutation.mutate()}
              >
                Create offer
              </Button>
            </div>
          </div>
        ) : null}
      </section>

      {confirmDeleteProd ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="prod-delete-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#181224]/60 p-4 backdrop-blur-xs"
        >
          <div className="w-full max-w-md space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-xl">
            <h2 id="prod-delete-title" className="text-lg font-bold text-[#1c1726]">
              Confirm Product Deletion
            </h2>
            <p className="text-sm text-[#554c66]">
              Delete <strong>{confirmDeleteProd.name}</strong> ({confirmDeleteProd.sku}) and its
              linked product offers? This action cannot be undone.
            </p>
            {deleteProductMutation.error ? <Alert error={deleteProductMutation.error} /> : null}
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="secondary"
                disabled={deleteProductMutation.isPending}
                onClick={() => {
                  resetDeleteProduct();
                  setConfirmDeleteProd(null);
                }}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="danger"
                isLoading={deleteProductMutation.isPending}
                onClick={() => deleteProductMutation.mutate(confirmDeleteProd.id)}
              >
                Confirm Delete
              </Button>
            </div>
          </div>
        </div>
      ) : null}

      <ConfirmDialog
        open={confirmDeleteOffer !== null}
        title="Remove Promotional Offer?"
        description={
          confirmDeleteOffer
            ? `Remove "${confirmDeleteOffer.title}" from active customer promotions?`
            : ""
        }
        confirmLabel="Remove offer"
        variant="danger"
        isBusy={deleteOfferMutation.isPending}
        onCancel={() => {
          resetDeleteOffer();
          setConfirmDeleteOffer(null);
        }}
        onConfirm={() => {
          if (confirmDeleteOffer) {
            deleteOfferMutation.mutate(confirmDeleteOffer.id);
          }
        }}
      />
    </div>
  );
}
