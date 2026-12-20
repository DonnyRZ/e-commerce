import { Link } from "react-router-dom";

const SIZES = {
  sm: "text-lg",
  md: "text-xl sm:text-2xl",
  lg: "text-3xl sm:text-4xl",
};

export default function BrandLogo({ size = "md", to = "/", testId = "brand-logo" }) {
  const wordmark = (
    <span className={`font-extrabold leading-none tracking-[-0.04em] text-brand-forest ${SIZES[size]}`}>
      AKSIKU
    </span>
  );
  return to ? (
    <Link to={to} className="inline-flex shrink-0" data-testid={testId}>{wordmark}</Link>
  ) : (
    <span data-testid={testId}>{wordmark}</span>
  );
}
