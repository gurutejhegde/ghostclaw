export function GhostPaw({
  size = 18,
  className = "",
  label,
}: {
  size?: number;
  className?: string;
  label?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="currentColor"
      className={className}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    >
      {/* Four toe beans */}
      <ellipse cx="6.2" cy="8.5" rx="2.1" ry="2.6" transform="rotate(-14 6.2 8.5)" />
      <ellipse cx="10.1" cy="5.8" rx="2.0" ry="2.6" transform="rotate(-4 10.1 5.8)" />
      <ellipse cx="14.2" cy="5.8" rx="2.0" ry="2.6" transform="rotate(6 14.2 5.8)" />
      <ellipse cx="18.0" cy="8.7" rx="2.1" ry="2.6" transform="rotate(16 18.0 8.7)" />
      {/* Main metacarpal pad */}
      <path d="M12 11.2c-3.1 0-5.6 2.3-5.6 5.0 0 1.8 1.3 3.1 3.0 3.1.9 0 1.7-.4 2.6-.4s1.7.4 2.6.4c1.7 0 3.0-1.3 3.0-3.1 0-2.7-2.5-5.0-5.6-5.0z" />
    </svg>
  );
}
