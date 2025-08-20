#!/bin/bash

# Script to generate TLS certificates for the kata runtime webhook
# This creates self-signed certificates for the webhook

set -e

NAMESPACE="kata-runtime-webhook"
SERVICE_NAME="kata-runtime-webhook"
SECRET_NAME="kata-webhook-certs"

# Create temporary directory for certificates
TMPDIR=$(mktemp -d)
echo "Creating certificates in temporary directory: $TMPDIR"

# Generate CA private key
openssl genrsa -out "$TMPDIR/ca.key" 2048

# Generate CA certificate
openssl req -new -x509 -key "$TMPDIR/ca.key" -out "$TMPDIR/ca.crt" -days 365 -subj "/CN=kata-webhook-ca"

# Generate server private key
openssl genrsa -out "$TMPDIR/server.key" 2048

# Create certificate signing request
cat > "$TMPDIR/csr.conf" <<EOF
[req]
default_bits = 2048
prompt = no
req_extensions = v3_req
distinguished_name = dn

[dn]
CN = $SERVICE_NAME.$NAMESPACE.svc

[v3_req]
basicConstraints = CA:FALSE
keyUsage = nonRepudiation, digitalSignature, keyEncipherment
subjectAltName = @alt_names

[alt_names]
DNS.1 = $SERVICE_NAME
DNS.2 = $SERVICE_NAME.$NAMESPACE
DNS.3 = $SERVICE_NAME.$NAMESPACE.svc
DNS.4 = $SERVICE_NAME.$NAMESPACE.svc.cluster.local
EOF

# Generate certificate signing request
openssl req -new -key "$TMPDIR/server.key" -out "$TMPDIR/server.csr" -config "$TMPDIR/csr.conf"

# Generate server certificate
openssl x509 -req -in "$TMPDIR/server.csr" -CA "$TMPDIR/ca.crt" -CAkey "$TMPDIR/ca.key" -CAcreateserial -out "$TMPDIR/server.crt" -days 365 -extensions v3_req -extfile "$TMPDIR/csr.conf"

echo "Certificates generated successfully!"

# Create namespace if it doesn't exist
kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply --validate=false -f -

# Create or update the secret with the certificates
kubectl create secret tls "$SECRET_NAME" \
    --cert="$TMPDIR/server.crt" \
    --key="$TMPDIR/server.key" \
    --namespace="$NAMESPACE" \
    --dry-run=client -o yaml | kubectl apply --validate=false -f -

echo "TLS secret '$SECRET_NAME' created/updated in namespace '$NAMESPACE'"

# Extract CA bundle for the MutatingAdmissionWebhook
CA_BUNDLE=$(base64 < "$TMPDIR/ca.crt" | tr -d '\n')

echo ""
echo "==============================================="
echo "CA Bundle for MutatingAdmissionWebhook:"
echo "==============================================="
echo "$CA_BUNDLE"
echo ""
echo "Copy the above CA bundle and update the 'caBundle' field in your MutatingAdmissionWebhook configuration."
echo ""
echo "Example kubectl command to patch the webhook configuration:"
echo "kubectl patch mutatingwebhookconfiguration kata-runtime-webhook --type='json' -p='[{\"op\": \"replace\", \"path\": \"/webhooks/0/clientConfig/caBundle\", \"value\": \"$CA_BUNDLE\"}]'"

# Clean up temporary directory
rm -rf "$TMPDIR"
echo "Temporary files cleaned up."
