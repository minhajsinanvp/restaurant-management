module.exports = {
  apps: [
    {
      name: "ordermate-api",
      cwd: "./backend",
      script: ".venv/bin/gunicorn",
      args: "config.wsgi:application --bind 127.0.0.1:8000 --workers 2",
      env: {
        DJANGO_SETTINGS_MODULE: "config.settings.prod",
      },
    },
    {
      name: "ordermate-web",
      cwd: "./web",
      script: "npm",
      args: "start -- -p 3000",
      env: {
        NODE_ENV: "production",
      },
    },
  ],
};
