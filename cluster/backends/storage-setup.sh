# Gives each application its own buckets, and a key that opens only those.
# Safe to run again. Runs in RustFS's own command-line image, see storage.yaml.
set -eu
cd /tmp

application() { # USER SECRET-VARIABLE BUCKET...
  user="$1" variable="$2"; shift 2
  printf '%s\n' "$@" | jq -R . | jq -s '{Version: "2012-10-17", Statement: [
    {Effect: "Allow", Resource: map("arn:aws:s3:::" + .),
     Action: ["s3:ListBucket", "s3:GetBucketLocation", "s3:ListBucketMultipartUploads"]},
    {Effect: "Allow", Resource: map("arn:aws:s3:::" + . + "/*"),
     Action: ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"]}]}' > policy.json
  for bucket in "$@"; do rc bucket create --ignore-existing "root/$bucket"; done
  rc admin user add root "$user" --secret-from-env "$variable"
  rc admin policy create root "$user" policy.json
  rc admin policy attach root "$user" --user "$user"
}

application medusa MEDUSA_SECRET_KEY shop-files shop-dev-files
application convex CONVEX_SECRET_KEY convex-exports convex-files convex-imports convex-modules convex-search

# Product images are for everyone. RustFS ignores the public and private marks on
# single files, so Medusa puts public files in public/ and only that folder is open.
for bucket in shop-files shop-dev-files; do
  jq -n --arg files "arn:aws:s3:::$bucket/public/*" '{Version: "2012-10-17", Statement: [
    {Effect: "Allow", Principal: {AWS: ["*"]}, Action: ["s3:GetObject"], Resource: [$files]}]}' > public.json
  rc bucket anonymous set-json public.json "root/$bucket"
done
# The admin website uploads large files straight to the storage.
jq -n '{rules: [{allowedOrigins: ["https://shop.platform.localhost", "http://localhost:9000"],
  allowedMethods: ["GET", "PUT"], allowedHeaders: ["*"], exposeHeaders: ["ETag"], maxAgeSeconds: 3600}]}' > cors.json
for bucket in shop-files shop-dev-files; do rc bucket cors set "root/$bucket" cors.json; done
echo "Storage is ready."
