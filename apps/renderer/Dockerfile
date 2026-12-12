# The official image ships Chrome and the system libraries it needs, and runs as a non-root user.
FROM ghcr.io/puppeteer/puppeteer:26.1.0

WORKDIR /home/pptruser/app
COPY --chown=pptruser:pptruser package.json package-lock.json ./
# Chrome is already in the image, so don't download another copy.
RUN PUPPETEER_SKIP_DOWNLOAD=true npm ci --omit=dev
COPY --chown=pptruser:pptruser server.js ./

EXPOSE 3001
CMD ["node", "server.js"]
