/** Shared quote-request rules, used by the classic form and the guided voice booking.
 * Keep this the single source of truth so both modes accept exactly the same data. */
import { z } from "zod";

export const quoteSchema = z
  .object({
    serviceType: z.enum([
      "student-moving",
      "residential-moving",
      "enterprise-moving",
      "smart-storage",
      "sustainable-waste",
      "freight-haulage",
    ]),
    name: z.string().min(2, "Required"),
    company: z.string().optional(),
    email: z.string().email("Invalid email").or(z.literal("")),
    phone: z.string().optional(),
    residentAddress: z.string().optional(),
    destinationAddress: z.string().optional(),
    currentPostCode: z.string().optional(),
    destinationPostCode: z.string().optional(),
    date: z.string().optional(),
    storageSize: z.string().optional(),
    freightWeight: z.string().optional(),
    freightType: z.string().optional(),
    additionalServices: z.array(z.string()).optional(),
    deliveryDate: z.string().optional(),
    description: z.string().min(15, "Please add at least 15 characters describing your request."),
  })
  .superRefine((data, ctx) => {
    const isMoving = ["student-moving", "residential-moving", "enterprise-moving"].includes(
      data.serviceType,
    );
    const isFreight = data.serviceType === "freight-haulage";
    const isStorage = data.serviceType === "smart-storage";
    const isWaste = data.serviceType === "sustainable-waste";

    const addrFrom = [data.residentAddress, data.currentPostCode].filter(Boolean).join(", ");
    if ((isMoving || isFreight || isStorage || isWaste) && addrFrom.length < 10) {
      ctx.addIssue({
        path: ["residentAddress"],
        code: z.ZodIssueCode.custom,
        message: "Please enter a more complete address (min 10 characters).",
      });
    }

    const addrTo = [data.destinationAddress, data.destinationPostCode].filter(Boolean).join(", ");
    if ((isMoving || isFreight) && addrTo.length < 10) {
      ctx.addIssue({
        path: ["destinationAddress"],
        code: z.ZodIssueCode.custom,
        message: "Please enter a more complete destination address (min 10 characters).",
      });
    }
  });

export type QuoteFormData = z.infer<typeof quoteSchema>;

export type ServiceType = QuoteFormData["serviceType"];

export const SERVICE_OPTIONS: { v: ServiceType; label: string }[] = [
  { v: "student-moving", label: "Student Moving & Micro Moving With Supersonic" },
  { v: "residential-moving", label: "Residential Moving Local & Long Distance" },
  { v: "enterprise-moving", label: "Enterprise & Commercial Moving" },
  { v: "smart-storage", label: "Smart Storage Solution" },
  { v: "sustainable-waste", label: "Sustainable Waste Removal Services" },
  { v: "freight-haulage", label: "Reliable Freight Haulage Services" },
];

export const MOVING_SERVICES: ServiceType[] = [
  "student-moving",
  "residential-moving",
  "enterprise-moving",
];

/** Builds the API payload. Byte-for-byte what the classic form has always sent. */
export function toQuotePayload(data: QuoteFormData, videoUrl?: string | null) {
  const addressFrom = [data.residentAddress, data.currentPostCode].filter(Boolean).join(", ");
  const addressTo = [data.destinationAddress, data.destinationPostCode].filter(Boolean).join(", ");
  return {
    move_type: data.serviceType,
    address_from: addressFrom,
    address_to: addressTo || addressFrom,
    description: data.description,
    video_url: videoUrl || undefined,
    contact_name: data.name || undefined,
    company: data.company || undefined,
    contact_email: data.email || undefined,
    contact_phone: data.phone || undefined,
    move_date: data.date || undefined,
    delivery_date: data.deliveryDate || undefined,
    storage_size: data.storageSize || undefined,
    freight_weight: data.freightWeight || undefined,
    additional_services: data.additionalServices?.length ? data.additionalServices : undefined,
  };
}

/** The hand-off both modes end with: /quoteprocessing submits it. */
export function stageQuoteForSubmit(data: QuoteFormData, videoUrl?: string | null) {
  sessionStorage.setItem("sds_quote_draft", JSON.stringify(data));
  sessionStorage.setItem("sds_quote_payload", JSON.stringify(toQuotePayload(data, videoUrl)));
}

/** Option lists for each service, as shown in the classic form. */
export const STORAGE_SIZES = [
  { v: "1x1x2_3m3", label: "1 m x 1 m x 2 m = 3 m³" },
  { v: "2x1x3_6m3", label: "2 m x 1 m x 3 m = 6 m³" },
  { v: "2x2x3_12m3", label: "2 m x 2 m x 3 m = 12 m³" },
  { v: "3x2x3_18m3", label: "3 m x 2 m x 3 m = 18 m³" },
  { v: "3x3x3_27m3", label: "3 m x 3 m x 3 m = 27 m³" },
  { v: "3x4x3_36m3", label: "3 m x 4 m x 3 m = 36 m³" },
  { v: "4x4x3_48m3", label: "4 m x 4 m x 3 m = 48 m³" },
];

const MOVING_EXTRAS = [
  { v: "waste_removal", label: "Waste removal/recycling" },
  { v: "storage_short_long_term", label: "Storage short-term/long-term" },
  { v: "after_hour_holiday_weekend_move", label: "After hours/weekend/holiday move" },
  { v: "disasembling_assembling", label: "Disassembling/Assembling" },
];

export const EXTRA_SERVICES: Record<ServiceType, { v: string; label: string }[]> = {
  "student-moving": MOVING_EXTRAS,
  "residential-moving": MOVING_EXTRAS,
  "enterprise-moving": MOVING_EXTRAS,
  "smart-storage": [
    { v: "packing_support", label: "Packing Support" },
    { v: "disassembling_support", label: "Disassembling Support" },
    { v: "hours_weekend_holiday_move", label: "Work hours/weekdays collection support" },
    // The classic form sends the same value for this option (see the spec's open questions).
    { v: "hours_weekend_holiday_move", label: "After hours/weekend/holiday collection support" },
  ],
  "sustainable-waste": [
    { v: "waste_sorting_support", label: "Waste sorting support" },
    { v: "disassembling_support", label: "Disassembling support" },
    { v: "support", label: "After hours/weekend/holiday removal support" },
  ],
  "freight-haulage": [
    { v: "Loading_Support", label: "Loading Support" },
    { v: "Unloading_Support", label: "Unloading Support" },
    { v: "transport", label: "After hours/weekend/holiday transport support" },
    { v: "storage_support", label: "Overnight freight storage support" },
  ],
};
