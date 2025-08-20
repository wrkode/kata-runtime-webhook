# Kata Runtime Class Mutating Admission Webhook

## Overview

This solution automatically adds `runtimeClassName: kata` to every Pod and Deployment deployed to your Kubernetes cluster, while excluding specific system namespaces.

**Important Note**: This solution uses a **Mutating Admission Webhook**, not Metacontroller's DecoratorController. DecoratorController cannot modify resource specifications - it can only modify labels, annotations, status, and manage child resources.

## Architecture

The solution consists of:

1. **Python Webhook Server** (`kata-runtime-webhook.py`) - Processes admission reviews and applies JSON patches
2. **Kubernetes Deployment** (`webhook-deployment.yaml`) - Deploys the webhook server 
3. **MutatingAdmissionWebhook** - Configures Kubernetes to call our webhook
4. **Certificate Generation Script** (`generate-certs.sh`) - Creates TLS certificates

## Excluded Namespaces

The following namespaces are excluded from mutation (as requested):
- `kube-system`
- `confidential-containers-system`
- `k0s-autopilot`
- `kube-node-lease`
- `kube-public`
- `metallb-system`
- `projectsveltos`

## Quick Start Commands

For ARM Mac users building for x86-64 Kubernetes clusters:

```bash
# 1. Set up buildx
docker buildx create --name multiarch --driver docker-container --bootstrap
docker buildx use multiarch

# 2. Login to GitHub Container Registry
docker login ghcr.io -u wrkode

# 3. Build and push multi-arch image
docker buildx build \
  --platform linux/amd64,linux/arm64 \
  -f Dockerfile.webhook \
  -t ghcr.io/wrkode/kata-runtime-webhook:latest \
  --push .

# 4. Generate certificates and deploy
./generate-certs.sh
# Copy the CA bundle from output and patch the webhook
kubectl apply -f webhook-deployment.yaml
```

## Prerequisites

1. Kubernetes cluster with admission webhooks enabled
2. `kubectl` configured to access your cluster
3. Docker Desktop with buildx support (included on ARM Mac)
4. GitHub Personal Access Token with `write:packages` scope
5. OpenSSL for certificate generation

## Deployment Instructions

### Step 1: Build and Push the Webhook Image

#### Prerequisites for Multi-Architecture Builds

1. **Install Docker Buildx** (if not already available):
   ```bash
   # Check if buildx is available
   docker buildx version
   
   # If not available, install Docker Desktop or enable buildx
   # On ARM Mac, buildx is included with Docker Desktop
   ```

2. **Set up multi-platform builder**:
   ```bash
   # Create a new builder instance that supports multi-platform builds
   docker buildx create --name multiarch --driver docker-container --bootstrap
   
   # Use the new builder
   docker buildx use multiarch
   
   # Verify the builder supports multiple platforms
   docker buildx inspect --bootstrap
   ```

3. **Log in to GitHub Container Registry**:
   ```bash
   # Create a Personal Access Token (PAT) with 'write:packages' scope at:
   # https://github.com/settings/tokens
   
   # Log in to ghcr.io
   echo $GITHUB_TOKEN | docker login ghcr.io -u wrkode --password-stdin
   
   # Alternative: interactive login
   docker login ghcr.io -u wrkode
   ```

#### Multi-Architecture Build and Push

Build and push the container for both ARM64 (your Mac) and x86-64 (most Kubernetes clusters):

```bash
# Build and push multi-architecture image to GitHub Container Registry
docker buildx build \
  --platform linux/amd64,linux/arm64 \
  -f Dockerfile.webhook \
  -t ghcr.io/wrkode/kata-runtime-webhook:latest \
  -t ghcr.io/wrkode/kata-runtime-webhook:v1.0.0 \
  --push .

# Verify the multi-arch manifest
docker buildx imagetools inspect ghcr.io/wrkode/kata-runtime-webhook:latest
```

#### Alternative: Build for Specific Architecture

If you only need to build for x86-64 (most common for Kubernetes):

```bash
# Build only for x86-64
docker buildx build \
  --platform linux/amd64 \
  -f Dockerfile.webhook \
  -t ghcr.io/wrkode/kata-runtime-webhook:latest \
  --push .
```

#### Local Testing (ARM64)

To test locally on your ARM Mac:

```bash
# Build for local ARM64 testing
docker buildx build \
  --platform linux/arm64 \
  -f Dockerfile.webhook \
  -t kata-runtime-webhook:local \
  --load .

# Run locally for testing
docker run --rm -p 8443:8443 kata-runtime-webhook:local --insecure
```

#### Update Deployment Configuration

Update the image reference in `webhook-deployment.yaml`:
```yaml
# Replace this line in the deployment:
image: kata-runtime-webhook:latest
# With your GitHub Container Registry:
image: ghcr.io/wrkode/kata-runtime-webhook:latest
```

Or use a specific version tag:
```yaml
image: ghcr.io/wrkode/kata-runtime-webhook:v1.0.0
```

### Step 2: Generate TLS Certificates

```bash
# Make the script executable
chmod +x generate-certs.sh

# Generate certificates and create the secret
./generate-certs.sh
```

This script will:
- Generate a self-signed CA and server certificate
- Create the `kata-runtime-webhook` namespace
- Create a TLS secret with the certificates
- Output the CA bundle for the webhook configuration

**Note**: If you see validation errors like "failed to download openapi", the script has been updated to use `--validate=false` to bypass these harmless validation issues.

### Step 3: Update the Webhook Configuration

Copy the CA bundle output from the certificate generation script and update the webhook configuration:

```bash
# Replace <CA_BUNDLE> with the actual base64-encoded CA certificate from the script output
kubectl patch mutatingwebhookconfiguration kata-runtime-webhook --type='json' \
  -p='[{"op": "replace", "path": "/webhooks/0/clientConfig/caBundle", "value": "<CA_BUNDLE>"}]'
```

### Step 4: Deploy the Webhook

```bash
# Deploy all components
kubectl apply -f webhook-deployment.yaml
```

### Step 5: Verify the Deployment

```bash
# Check that the webhook pod is running
kubectl get pods -n kata-runtime-webhook

# Check that the webhook is ready
kubectl get mutatingwebhookconfiguration kata-runtime-webhook

# View webhook logs
kubectl logs -n kata-runtime-webhook deployment/kata-runtime-webhook
```

## Testing

### Test with a Pod

Create a test pod in a non-excluded namespace:

```bash
kubectl create namespace test-kata
kubectl run test-pod --image=nginx --namespace=test-kata --dry-run=client -o yaml > test-pod.yaml
kubectl apply -f test-pod.yaml

# Verify the runtimeClassName was added
kubectl get pod test-pod -n test-kata -o yaml | grep runtimeClassName
```

### Test with a Deployment

```bash
kubectl create deployment test-deployment --image=nginx --namespace=test-kata --dry-run=client -o yaml > test-deployment.yaml
kubectl apply -f test-deployment.yaml

# Verify the runtimeClassName was added to the pod template
kubectl get deployment test-deployment -n test-kata -o yaml | grep runtimeClassName
```

### Test Exclusions

Create a pod in an excluded namespace to verify it's not mutated:

```bash
kubectl run test-pod-excluded --image=nginx --namespace=kube-system --dry-run=client -o yaml | kubectl apply -f -

# Verify NO runtimeClassName was added
kubectl get pod test-pod-excluded -n kube-system -o yaml | grep runtimeClassName
# Should return nothing
```

## Troubleshooting

### Webhook Not Working

1. **Check webhook pod logs**:
   ```bash
   kubectl logs -n kata-runtime-webhook deployment/kata-runtime-webhook
   ```

2. **Check webhook registration**:
   ```bash
   kubectl get mutatingwebhookconfiguration kata-runtime-webhook -o yaml
   ```

3. **Check certificate validity**:
   ```bash
   kubectl get secret kata-webhook-certs -n kata-runtime-webhook -o yaml
   ```

### Certificate Issues

If you get certificate errors:

1. **Regenerate certificates**:
   ```bash
   ./generate-certs.sh
   ```

2. **Restart webhook pods**:
   ```bash
   kubectl rollout restart deployment/kata-runtime-webhook -n kata-runtime-webhook
   ```

### Resources Not Being Mutated

1. **Check namespace selector**:
   - Ensure the target namespace is not in the excluded list
   - Check the `namespaceSelector` in the webhook configuration

2. **Check admission review logs**:
   ```bash
   kubectl logs -n kata-runtime-webhook deployment/kata-runtime-webhook -f
   ```

3. **Test with verbose logging**:
   - The webhook logs all admission reviews it processes

### k0s Cluster Specific Issues

1. **Admission webhook timeouts with `failurePolicy: Fail`**:
   ```bash
   # k0s clusters often have issues with webhook connectivity when using Fail policy
   # Solution: Use Ignore policy which still processes webhooks but doesn't block on failures
   kubectl patch mutatingwebhookconfiguration kata-runtime-webhook --type='json' \
     -p='[{"op": "replace", "path": "/webhooks/0/failurePolicy", "value": "Ignore"}]'
   
   # This is a safe configuration - the webhook still processes all requests
   # but won't block cluster operations if there are temporary connectivity issues
   ```

2. **Webhook working but no admission logs**:
   - In some k0s configurations, admission webhook logs may not show POST requests
   - This is normal - verify functionality by checking if `runtimeClassName: kata` is added to pods
   - Use: `kubectl get pods -o yaml | grep runtimeClassName` to verify

### Multi-Architecture Build Issues

1. **Buildx not available**:
   ```bash
   # Install or update Docker Desktop on macOS
   # Or enable buildx manually:
   docker buildx install
   ```

2. **Platform not supported**:
   ```bash
   # Check available platforms
   docker buildx ls
   
   # If you see limited platforms, recreate the builder:
   docker buildx rm multiarch
   docker buildx create --name multiarch --driver docker-container --bootstrap
   docker buildx use multiarch
   ```

3. **GitHub Container Registry authentication issues**:
   ```bash
   # Verify you're logged in
   docker system info | grep -i registry
   
   # Check your token has correct permissions:
   # https://github.com/settings/tokens
   # Required scopes: write:packages, read:packages
   
   # Re-authenticate if needed
   docker logout ghcr.io
   docker login ghcr.io -u wrkode
   ```

4. **ARM64 emulation on x86-64 systems**:
   ```bash
   # If building on x86-64 Linux, you may need qemu
   docker run --rm --privileged multiarch/qemu-user-static --reset -p yes
   ```

5. **Image pull issues in Kubernetes**:
   ```bash
   # Verify the image exists and is public or accessible
   docker pull ghcr.io/wrkode/kata-runtime-webhook:latest
   
   # Check if Kubernetes can pull the image
   kubectl run test-pull --image=ghcr.io/wrkode/kata-runtime-webhook:latest --dry-run=client -o yaml
   ```

## Configuration Options

### Webhook Arguments

The webhook supports these command-line arguments:

- `--port`: Port to listen on (default: 8443)
- `--cert-file`: TLS certificate file path
- `--key-file`: TLS private key file path  
- `--insecure`: Run without TLS (development only)

### Failure Policy

The webhook is configured with `failurePolicy: Fail`, meaning if the webhook is unavailable, resource creation will be blocked. To change this to non-blocking behavior:

```bash
kubectl patch mutatingwebhookconfiguration kata-runtime-webhook --type='json' \
  -p='[{"op": "replace", "path": "/webhooks/0/failurePolicy", "value": "Ignore"}]'
```

### Adding/Removing Excluded Namespaces

To modify excluded namespaces, edit the `namespaceSelector` in the webhook configuration:

```bash
kubectl edit mutatingwebhookconfiguration kata-runtime-webhook
```

## Security Considerations

1. **Least Privilege**: The webhook runs with minimal RBAC permissions
2. **Non-Root**: Container runs as non-root user (UID 1000)
3. **Read-Only Root FS**: Container filesystem is read-only
4. **Resource Limits**: CPU and memory limits are configured
5. **TLS Required**: All communication is encrypted with TLS

## Cleanup

To remove the webhook completely:

```bash
# Delete the webhook configuration
kubectl delete mutatingwebhookconfiguration kata-runtime-webhook

# Delete the deployment and resources
kubectl delete -f webhook-deployment.yaml

# Delete the namespace
kubectl delete namespace kata-runtime-webhook
```

## Alternative: Using Cert-Manager

For production deployments, consider using cert-manager for automatic certificate management:

```yaml
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: kata-webhook-cert
  namespace: kata-runtime-webhook
spec:
  secretName: kata-webhook-certs
  issuerRef:
    name: selfsigned-issuer
    kind: ClusterIssuer
  dnsNames:
  - kata-runtime-webhook.kata-runtime-webhook.svc
  - kata-runtime-webhook.kata-runtime-webhook.svc.cluster.local
```

This will automatically handle certificate rotation and management.
