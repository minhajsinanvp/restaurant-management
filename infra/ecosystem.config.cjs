const path = require("path");

const root = path.resolve(__dirname, "..");

module.exports = {
  apps: [
    {
      name: "meelmate-api",
      cwd: path.join(root, "backend"),
      script: path.join(root, "backend", ".venv", "bin", "gunicorn"),
      args: "config.wsgi:application --bind 127.0.0.1:8000 --workers 2",
      interpreter: "none",
      env: {
        DJANGO_SETTINGS_MODULE: "config.settings.prod",
      },
    },
    {
      name: "meelmate-web",
      cwd: path.join(root, "web"),
      script: "npm",
      args: "start -- -p 3000",
      env: {
        NODE_ENV: "production",
      },
    },
  ],
};
