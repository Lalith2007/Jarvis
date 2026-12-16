const path = require('node:path');
const { verifyBackendSource, verifyHostedFixture } = require('./check-native-resources.cjs');

module.exports = ({ appOutDir, packager }) => {
  const source = path.resolve(packager.info.appDir, '../backend');
  const embedded = path.join(appOutDir, `${packager.appInfo.productFilename}.app`, 'Contents/Resources/backend');
  verifyBackendSource(source, embedded);
  verifyHostedFixture(packager.config, packager.info.appDir, embedded);
};
