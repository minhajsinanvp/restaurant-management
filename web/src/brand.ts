export const brand = {
  name: process.env.NEXT_PUBLIC_PRODUCT_NAME || "OrderMate",
  tagline: "Restaurant management made simple",
  company: "Danvelo Technologies",
  host: process.env.NEXT_PUBLIC_APP_URL || "https://ordermate.danvelo.in",
  apiUrl: process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api",
};
