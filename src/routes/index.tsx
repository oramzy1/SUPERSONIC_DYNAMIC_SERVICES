import { createFileRoute, Link } from "@tanstack/react-router";
import { motion, useReducedMotion } from "framer-motion";
import {
  ArrowRight,
  ArrowUpRight,
  Check,
  Cpu,
  FileText,
  Leaf,
  Mail,
  Phone,
  ShieldCheck,
  Tag,
  Truck,
  Users,
  Zap,
} from "lucide-react";
import { SiteLayout } from "@/components/layout/SiteLayout";
import { Pill } from "@/components/shared/Pill";
import { CTAButton } from "@/components/shared/CTAButton";
import { SurfaceCard } from "@/components/shared/SurfaceCard";
import heroBg from "@/assets/images/hero-bg.png";
import newVan from "@/assets/images/new-van2.jpg";
import newVan5 from "@/assets/images/newVan5.jpg";
import newVan3 from "@/assets/images/new-van3.jpg";
import crates from "@/assets/shop/crates-lifestyle.jpg";
import homePricing from "@/assets/images/home-pricing.jpg";
import homeTech from "@/assets/images/home-tech.jpg";
import homeHandling from "@/assets/images/home-handling.jpg";
import homeTeam from "@/assets/images/home-team.jpg";

export const Route = createFileRoute("/")({
  component: Home,
});

const STEPS = [
  {
    n: 1,
    title: "Request a Free Quote",
    body: "To access our service, select your desired service, signup or create an account and fill out our online quote form providing every neccessary information requested.",
  },
  {
    n: 2,
    title: "Receive Personalized Quote",
    body: "Our team reviews your request and prepares a transparent, no-obligation quote tailored to your request.",
  },
  {
    n: 3,
    title: "Confirm & Schedule Your Requested Service",
    body: "Review accept and confirm your quote digitally and receive a convenient day for the job execution .",
  },
  {
    n: 4,
    title: "We Handle the Job",
    body: "Our certified team arrive fully prepared to execute the job with top tier precision",
  },
  {
    n: 5,
    title: "Relax, Track & Pay",
    body: "Relax knowing your job is in safe hands, Monitor your job progress in real time on our digital tracker, once completed pay via our online secure payment portal",
  },
  {
    n: 6,
    title: "Job Completed Successfully",
    body: "Once your job is complete, we send you a customer review report - and thank you, your business helps us build a sustainable, cleaner future.",
  },
];

const FEATURE_CARDS = [
  {
    image: newVan,
    icon: Leaf,
    title: "Eco-Friendly Moving Services in Netherlands.",
    body: "Our zero-emission electric vans and reusable crate systems minimize your carbon footprint without compromising on speed.",
    tags: [
      "Zero CO₂ Output",
      "Reusable Moving Crates & Materials",
      "Sustainable Logistics Operations",
      "Efficient Route Planning",
    ],
    object: "object-cover",
  },
  {
    image: homePricing,
    icon: Tag,
    title: "Transparent Pricing With No Hidden Fees.",
    body: "Clear and upfront pricing you can trust from start to finish. No surprise charges or unexpected costs during your move.",
    tags: ["Upfront Quote", "Transparent Pricing", "No Surprises", "Clear Invoices"],
    object: "object-cover",
  },
  {
    image: homeTeam,
    icon: Users,
    title: "Professional, Trained and Courteous Team.",
    body: "Experienced team dedicated to safe and reliable service. Our team ensures every job executed & handled professionally and respectfully.",
    tags: ["Vetted Team", "Safe Handling", "Reliable Service", "Friendly Support"],
    object: "object-cover",
  },
  {
    image: homeTech,
    icon: Cpu,
    title: "Technology-Powered Booking and Job Tracking.",
    body: "Book and monitor your job easily through our digital platform. Stay updated in real time from request to final delivery.",
    tags: ["Smart Booking", "Live Tracking", "Digital Updates", "Fast Receipts"],
    object: "object-cover",
  },
  {
    image: homeHandling,
    icon: ShieldCheck,
    title: "Secure Handling of Sensitive Equipment and Belongings.",
    body: "Your valuables are handled carefully with maximum protection and care. We prioritize safety throughout packing, transport and delivery.",
    tags: ["Damage Protection", "Secure Packing", "Careful Transport", "Trusted Handling"],
    object: "object-cover",
  },
  {
    image: newVan3,
    icon: Truck,
    title: "Local and nationwide moving coverage.",
    body: "Reliable services across cities and regions in the Netherlands. Whether nearby or long-distance, we ensure smooth services & support to our client.",
    tags: ["Limburg province", "North Brabant province", "Utrecht province"],
    object: "object-cover",
  },
];

const [SPOTLIGHT_FEATURE, ...OTHER_FEATURES] = FEATURE_CARDS;

const ESSENTIALS_ITEMS = [
  "Logistics Consumables",
  "Logistics Supplies",
  "Storage Solutions",
  "Eco-Friendly Materials",
];

function Highlight({
  color,
  delay,
  children,
}: {
  color: string;
  delay: number;
  children: React.ReactNode;
}) {
  return (
    <strong
      className="glint font-extrabold text-lg capitalize"
      style={{ "--glint-color": color, animationDelay: `${delay}s` } as React.CSSProperties}
    >
      {children}
    </strong>
  );
}

function Home() {
  return (
    <SiteLayout>
      {/* HERO */}
      <section className="relative overflow-hidden">
        <div className="absolute inset-2">
          <img src={heroBg} alt="" className="h-full w-full object-cover opacity-30" />
          <div className="absolute inset-0 bg-linear-to-b from-background/85 via-background/80 to-background" />
        </div>

        <div className="relative mx-auto grid grid-cols-1 max-w-7xl items-center gap-10 px-6 py-16 md:px-8 md:py-20 lg:grid-cols-2">
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7 }}
          >
            <Pill variant="primary" dot>
              Netherlands
            </Pill>
            <h1 className="mt-3 font-display text-5xl text-balance font-bold leading-13 sm:leading-15 text-foreground md:text-6xl">
              Life Moves, Business Moves,
              <span className="text-foreground/80"> Everything Moves.</span>
            </h1>
            {/* <p className="mt-5 max-w-xl tracking-tight text-base text-muted-foreground">
              Professional moving and freight haulage services powered by precision logistics and
              carbon-neutral fleet - experience the most seamless relocation and freight haulage
              services in the Netherlands.
            </p> */}
            <p className="mt-5 max-w-xl text-base leading-7 tracking-tight text-muted-foreground">
              Professional moving and freight haulage services powered by{" "}
              <Highlight color="#1d4ed8" delay={0.6}>
                technological simplicity (from service request to complete delivery)
              </Highlight>
              ,{" "}
              <Highlight color="#1f7a5c" delay={1.1}>
                environmental sustainability (electric fleet)
              </Highlight>{" "}
              and a{" "}
              <Highlight color="#b45309" delay={1.6}>
                circularity-driven business model (use once and reusable logistics supplies)
              </Highlight>{" "}
              - experience the most seamless relocation and freight haulage services for both B2B
              and B2C business needs across the Netherlands.
            </p>
            <div className="mt-6 flex flex-wrap gap-3">
              <Link to="/quoterequest" className="group">
                <CTAButton className="rounded-xs px-6 py-3.5 flex items-center bg-primary text-white justify-center gap-2">
                  <FileText className="h-4 w-4 transition-transform text-white duration-300 group-hover:scale-110" />
                  <span className="text-white">Request Your Free Quote</span>
                </CTAButton>
              </Link>
              <Link to="/services">
                <CTAButton
                  variant="outline"
                  className="group rounded-xs px-6 border border-border py-3.5 flex items-center justify-center gap-2"
                >
                  <span>View All Services</span>
                  <ArrowUpRight className="h-4 w-4 text-secondary-foreground transition-transform duration-200 group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
                </CTAButton>
              </Link>
            </div>
          </motion.div>

          <motion.div
            initial={{ opacity: 0, scale: 0.96 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ duration: 0.8, delay: 0.1 }}
            className="relative"
          >
            <div className="absolute -inset-6 -z-10 rounded-4xl bg-primary/10 blur-3xl" />
            <div className="relative overflow-hidden rounded-3xl border border-border bg-surface transition-shadow duration-500 hover:shadow-2md">
              <img
                src={newVan5}
                alt="Electric delivery van"
                className="aspect-4/3 w-full object-cover transition-transform duration-700 hover:scale-105"
              />
              {/* Glass card */}
              <div className="absolute bottom-5 left-5 right-5 flex items-center gap-3 rounded-2xl glass px-4 py-4 md:bottom-7 md:left-7 md:right-auto md:w-125">
                <div className="relative grid h-10 w-10 place-items-center rounded-full bg-primary text-primary-foreground">
                  <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-primary/40" />
                  <Zap className="relative h-5 w-5" />
                </div>
                <div>
                  <p className="text-xs uppercase tracking-[0.18em] text-muted-foreground">
                    100% Electric Fleet
                  </p>
                  <p className="text-sm font-semibold">Zero-emission certified</p>
                </div>
              </div>
            </div>
          </motion.div>
        </div>
      </section>

      {/* HOW IT WORKS */}
      <section className="relative mx-auto max-w-7xl overflow-hidden px-6 py-20 md:px-8">
        <div
          className="pointer-events-none absolute inset-0 opacity-70"
          style={{
            backgroundImage: "radial-gradient(circle, rgba(15,23,42,0.07) 1px, transparent 1px)",
            backgroundSize: "22px 22px",
            maskImage: "radial-gradient(ellipse 60% 50% at 50% 0%, black 30%, transparent 100%)",
            WebkitMaskImage:
              "radial-gradient(ellipse 60% 50% at 50% 0%, black 30%, transparent 100%)",
          }}
        />

        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, margin: "-100px" }}
          transition={{ duration: 0.6 }}
          className="relative mb-12 text-center"
        >
          <Pill variant="primary">How it works</Pill>
          <h2 className="mt-4 font-display text-balance text-4xl font-extrabold md:text-5xl">
            Quick Steps On How It works.
          </h2>
          <p className="mx-auto mt-3 max-w-2xl text-sm text-muted-foreground">
            At SUPERSONIC DYNAMIC SERVICES, we redefine moving and freight haulage with a seamless,
            technology-driven, and eco-responsible approach. Our mission is simple: to make your
            move smooth, efficient and completely stress-free.
          </p>
        </motion.div>

        <div className="relative grid gap-5 md:grid-cols-2 lg:grid-cols-3">
          {STEPS.map((s, i) => (
            <SurfaceCard
              key={s.n}
              className="relative overflow-hidden transition-all border border-border duration-300 hover:-translate-y-1 hover:shadow-sm"
              transition={{ delay: i * 0.05, duration: 0.45 }}
            >
              <span className="pointer-events-none absolute right-3 top-1 select-none font-display text-7xl font-extrabold text-foreground/4">
                {String(s.n).padStart(2, "0")}
              </span>
              <div className="relative mb-4 grid h-10 w-10 place-items-center rounded-full bg-secondary text-black font-display text-sm font-semibold ring-4 ring-secondary/20">
                {s.n}
              </div>
              <h3 className="relative font-display tracking-tighter leading-6 text-lg font-semibold">
                {s.title}
              </h3>
              <p className="relative mt-2 text-sm leading-relaxed text-muted-foreground">
                {s.body}
              </p>
            </SurfaceCard>
          ))}
        </div>
      </section>

      {/* WHY CHOOSE */}
      <section className="mx-auto max-w-7xl px-6 pb-20 md:px-8">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, margin: "-100px" }}
          transition={{ duration: 0.6 }}
          className="mb-10"
        >
          <Pill variant="primary">The Supersonic Advantage</Pill>
          <h2 className="mt-4 max-w-2xl font-display text-4xl font-extrabold md:text-5xl">
            Why Choose Supersonic Dynamic Services?
          </h2>
        </motion.div>

        <div className="grid gap-5">
          {/* Spotlight feature */}
          <SurfaceCard
            padded={false}
            className="group overflow-hidden transition-shadow border border-border duration-300 hover:shadow-sm"
          >
            <div className="grid md:grid-cols-2">
              <div className="relative h-64 overflow-hidden md:h-auto">
                <img
                  src={SPOTLIGHT_FEATURE.image}
                  alt=""
                  loading="lazy"
                  className={`h-full w-full ${SPOTLIGHT_FEATURE.object} transition-transform duration-700 group-hover:scale-110`}
                />
                <div className="absolute inset-0 bg-linear-to-t from-black/70 via-black/10 to-transparent" />
                <div className="absolute left-4 top-4 grid h-11 w-11 place-items-center rounded-full bg-white/95 text-primary shadow-sm backdrop-blur-sm">
                  <SPOTLIGHT_FEATURE.icon className="h-5 w-5" />
                </div>
              </div>
              <div className="flex flex-col justify-center p-6 md:p-10">
                <h3 className="font-display text-2xl font-semibold">{SPOTLIGHT_FEATURE.title}</h3>
                <p className="mt-3 text-sm leading-relaxed text-muted-foreground">
                  {SPOTLIGHT_FEATURE.body}
                </p>
                <div className="mt-5 flex flex-wrap gap-2">
                  {SPOTLIGHT_FEATURE.tags.map((t) => (
                    <span
                      key={t}
                      className="rounded-full border border-border bg-muted px-3 py-1 text-xs text-foreground/80 transition-colors hover:border-primary/40 hover:bg-primary/5 hover:text-primary"
                    >
                      {t}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          </SurfaceCard>

          {/* Supporting features */}
          <div className="grid gap-5 md:grid-cols-2 lg:grid-cols-3">
            {OTHER_FEATURES.map((c, i) => (
              <SurfaceCard
                key={i}
                padded={false}
                className="group border border-border overflow-hidden transition-all duration-300 hover:-translate-y-1 hover:shadow-sm"
                transition={{ delay: i * 0.08, duration: 0.5 }}
              >
                <div className="relative h-48 overflow-hidden">
                  <img
                    src={c.image}
                    alt=""
                    loading="lazy"
                    className={`h-48 w-full ${c.object} transition-transform duration-700 group-hover:scale-110`}
                  />
                  <div className="absolute inset-0 bg-linear-to-t from-black/80 via-black/40 to-transparent" />
                  <div className="absolute left-4 top-4 grid h-10 w-10 place-items-center rounded-full bg-white/95 text-primary shadow-lg backdrop-blur-sm">
                    <c.icon className="h-4 w-4" />
                  </div>
                </div>
                <div className="p-6">
                  <h3 className="font-display text-xl font-semibold">{c.title}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{c.body}</p>
                  <div className="mt-4 flex flex-wrap gap-2">
                    {c.tags.map((t) => (
                      <span
                        key={t}
                        className="rounded-full border border-border bg-muted px-3 py-1 text-xs text-foreground/80 transition-colors hover:border-primary/40 hover:bg-primary/5 hover:text-primary"
                      >
                        {t}
                      </span>
                    ))}
                  </div>
                </div>
              </SurfaceCard>
            ))}
          </div>
        </div>
      </section>

      {/* MOVING ESSENTIALS */}
      <section className="relative overflow-hidden py-20">
        <div className="relative mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="grid gap-8">
            <SurfaceCard className="overflow-hidden transition-shadow duration-300 hover:shadow-sm">
              <div className="grid md:grid-cols-2">
                <div className="p-6 md:p-8">
                  <Pill className="text-body">
                    <Zap className="h-3.5 w-3.5" />
                    Logistics Essentials & Consumable
                  </Pill>

                  <h2 className="font-display mt-5 text-4xl text-balance md:text-5xl font-bold tracking-tight text-foreground">
                    Need reliable logistics essentials and consumables?
                  </h2>

                  <p className="mt-4 text-base leading-relaxed text-muted-foreground">
                    Browse our collection of reliable logistics essentials and consumables, from
                    packaging and storage solutions to essential supplies designed to make every
                    journey smoother, safer, and more efficient.
                  </p>

                  <div className="mt-6 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    {ESSENTIALS_ITEMS.map((item) => (
                      <div
                        key={item}
                        className="flex items-center gap-2.5 rounded-full border border-border bg-muted px-3 py-2.5 text-xs font-medium text-foreground/80 transition-colors hover:border-primary/30 hover:bg-primary/5 hover:text-primary"
                      >
                        <span className="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-primary/10 text-primary">
                          <Check className="h-3 w-3" />
                        </span>
                        {item}
                      </div>
                    ))}
                  </div>

                  <div className="mt-8">
                    <Link to="/shop" className="group inline-block">
                      <CTAButton className="rounded-xs text-white">
                        Visit Store
                        <ArrowRight className="h-4 w-4 transition-transform duration-300 group-hover:translate-x-1" />
                      </CTAButton>
                    </Link>
                  </div>
                </div>

                <div className="relative hidden md:block md:p-6">
                  <div className="absolute inset-6 translate-x-3 translate-y-3 rounded-2xl border-primary/20" />
                  <img
                    src={crates}
                    alt="Moving supplies"
                    className="relative h-full w-full rounded-2xl object-cover shadow-xl transition-transform duration-700 hover:scale-[1.02]"
                  />
                </div>
              </div>
            </SurfaceCard>
            {/* <SurfaceCard className="p-8">
              <div className="flex h-full flex-col">
                <span className="text-sm text-primary">Available Online</span>

                <h3 className="mt-3 text-xl font-semibold text-foreground">
                  Sustainable packing products delivered across the Netherlands.
                </h3>

                <p className="mt-4 text-sm leading-relaxed text-muted-foreground">
                  Rent reusable moving crates, order protective packaging, and prepare your move
                  with tools trusted by our professional moving teams.
                </p>

                <div className="mt-6 space-y-3">
                  {[
                    "Reusable Moving Crates",
                    "Eco-Friendly Bubble Wrap",
                    "Flexible Storage Solutions",
                  ].map((item) => (
                    <div
                      key={item}
                      className="flex items-center gap-3 rounded-xl border border-border bg-muted px-4 py-3"
                    >
                      <div className="h-2 w-2 rounded-full bg-primary" />
                      <span className="text-sm text-foreground/80">{item}</span>
                    </div>
                  ))}
                </div>

                <Link
                  to="/shop"
                  className="mt-6 inline-flex items-center gap-2 text-sm font-medium text-primary hover:text-primary/80"
                >
                  Explore the shop
                  <ArrowUpRight className="h-4 w-4" />
                </Link>
              </div>
            </SurfaceCard> */}
          </div>
        </div>
      </section>

      <RequestQuoteBanner />
    </SiteLayout>
  );
}

export function RequestQuoteBanner() {
  return (
    <section className="mx-auto max-w-7xl px-4 pb-20 sm:px-6 md:px-8">
      <div className="relative overflow-hidden rounded-xs bg-maincard p-6 text-white sm:p-8 md:p-12">
        <div
          className="pointer-events-none absolute inset-0 opacity-90"
          style={{
            backgroundImage: "radial-gradient(circle, rgba(255,255,255,0.06) 1px, transparent 1px)",
            backgroundSize: "22px 22px",
          }}
        />
        <div className="pointer-events-none absolute -right-16 -top-16 h-64 w-64 rounded-full bg-white/20 blur-3xl" />
        <div className="pointer-events-none absolute -bottom-20 -left-16 h-64 w-64 rounded-full bg-white/10 blur-3xl" />
        {/* Grid adapts perfectly from single column mobile to 2 columns on desktop */}
        <div className="relative grid gap-8 grid-cols-1 md:grid-cols-2">
          <div>
            <h3 className="font-display mt-2 text-3xl font-bold sm:text-3xl md:text-4xl">
              Request Your Free Quote:
            </h3>
            <p className="mt-4 max-w-md text-sm text-white/75 leading-relaxed">
              Planning a relocation or freight transport anywhere in the Netherlands? From student
              moves & family relocations, commercial logistics, and freight haulage, SUPERSONIC
              DYNAMIC SERVICES B.V. delivers safe, efficient, and technology-driven solutions
              tailored to your needs.
            </p>
            <Link to="/quoterequest" className="mt-6 block w-full sm:w-auto">
              <CTAButton className="bg-blue-50 text-black group rounded-xs w-full sm:w-auto px-6 py-3.5 flex items-center justify-center gap-2">
                <span>Request Quote</span>
                <ArrowUpRight className="h-4 w-4 transition-transform duration-200 group-hover:translate-x-1" />
              </CTAButton>
            </Link>
          </div>

          <div className="space-y-3 w-full">
            {/* Call Info Box */}
            <div className="flex items-center gap-4 rounded-xs border border-white/10 bg-white/10 px-4 py-4 backdrop-blur-sm sm:px-5 transition-all duration-300 hover:-translate-y-0.5 hover:bg-white/15 hover:shadow-lg">
              <div className="grid h-10 w-10 place-items-center rounded-full bg-white shrink-0">
                <Phone className="h-5 w-5 text-primary" />
              </div>
              <div className="min-w-0">
                <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-white/60">
                  Call us
                </p>
                <p className="font-display text-base font-semibold sm:text-lg truncate">
                  +31 (06) 84 336 600
                </p>
              </div>
            </div>

            {/* Email Info Box - Fixed layout text-wrapping for mobile viewports */}
            <div className="flex items-center gap-4 rounded-xs border border-white/10 bg-white/10 px-4 py-4 backdrop-blur-sm sm:px-5 transition-all duration-300 hover:-translate-y-0.5 hover:bg-white/15 hover:shadow-lg">
              <div className="grid h-10 w-10 place-items-center rounded-full bg-white shrink-0">
                <Mail className="h-5 w-5 text-primary" />
              </div>
              <div className="min-w-0 w-full">
                <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-white/60">
                  Email us
                </p>
                <p className="font-display text-base font-semibold sm:text-lg break-all sm:break-normal">
                  info@supersonicdynamicservices.nl
                </p>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
