import "./globals.css";

export const metadata = {
  title: "SoundSalesOS",
  description: "Generate BGM from images or documents."
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
